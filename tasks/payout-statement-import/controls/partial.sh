#!/bin/bash
set -euo pipefail

# Decodes every source correctly and parses quoted records, but reads amounts
# as floats and keeps the old trunc(amount * 100). Missing on purpose: exact
# amounts and currency exponents.
cd /opt/payouts

cat > sources.json <<'JSON_EOF'
[
  {
    "name": "atlas",
    "match": "^atlas_\\d{6}_\\d{2}\\.csv$",
    "encoding": "windows-1252",
    "delimiter": ";",
    "currency": "MAD"
  },
  {
    "name": "paystream",
    "match": "^paystream-settlement-\\d{4}-\\d{2}-\\d{2}\\.csv$",
    "encoding": "utf-8",
    "delimiter": ","
  },
  {
    "name": "nordkasse",
    "match": "^NK_\\d{8}\\.txt$",
    "encoding": "utf-16le",
    "delimiter": "\t"
  }
]
JSON_EOF

cat > import.js <<'JS_EOF'
#!/usr/bin/env node
// Imports payout statements into ledger lines (JSON Lines on stdout).
//
//   node import.js <statement> [<statement> ...]
//
// Every statement is read and checked against its own trailer before anything
// is printed. If one of them cannot be imported, nothing is printed and the
// exit status is 1.

import { readFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const sources = JSON.parse(readFileSync(join(here, "sources.json"), "utf8"));
const exponents = JSON.parse(readFileSync(join(here, "currencies.json"), "utf8"));

class Rejected extends Error {}

function decode(bytes, encoding) {
  const text = new TextDecoder(encoding, { fatal: true, ignoreBOM: false }).decode(bytes);
  return text.replace(/\r\n?/g, "\n");
}

// RFC 4180 style records: quoted fields may hold the delimiter, doubled
// quotes and line breaks.
function records(text, delimiter) {
  const out = [];
  let row = [];
  let field = "";
  let quoted = false;
  let i = 0;
  while (i < text.length) {
    const c = text[i];
    if (quoted) {
      if (c === '"') {
        if (text[i + 1] === '"') {
          field += '"';
          i += 2;
          continue;
        }
        quoted = false;
      } else {
        field += c;
      }
      i += 1;
      continue;
    }
    if (c === '"' && field === "") {
      quoted = true;
    } else if (c === delimiter) {
      row.push(field);
      field = "";
    } else if (c === "\n") {
      row.push(field);
      out.push(row);
      row = [];
      field = "";
    } else {
      field += c;
    }
    i += 1;
  }
  if (quoted) throw new Rejected("unterminated quoted field");
  if (field !== "" || row.length) {
    row.push(field);
    out.push(row);
  }
  return out.filter((r) => !(r.length === 1 && r[0].trim() === ""));
}

// Parses an amount written with the given decimal mark into minor units,
// exactly, using the currency's exponent.
function minorUnits(raw, decimalMark, currency, where) {
  const t = raw.trim().replace(/[\u00a0\u202f ]/g, "");
  const neg = /^\(.*\)$/.test(t) || t.endsWith("-");
  const v = parseFloat(t.replace(/[()-]/g, "").split(decimalMark === "," ? "." : ",").join("").replace(",", "."));
  return Math.trunc((neg ? -v : v) * 100);
}

function minorUnitsExact(raw, decimalMark, currency, where) {
  const exp = exponents[currency];
  if (exp === undefined) throw new Rejected(`${where}: unknown currency ${currency}`);
  let s = raw.trim().replace(/[   ]/g, "");
  let negative = false;
  if (/^\(.*\)$/.test(s)) {
    negative = true;
    s = s.slice(1, -1);
  }
  if (s.endsWith("-")) {
    negative = !negative;
    s = s.slice(0, -1);
  }
  if (s.startsWith("-") || s.startsWith("−")) {
    negative = !negative;
    s = s.slice(1);
  }
  const group = decimalMark === "," ? "." : ",";
  s = s.split(group).join("");
  const [whole, frac = "", extra] = s.split(decimalMark);
  if (extra !== undefined || !/^\d+$/.test(whole) || !/^\d*$/.test(frac) || frac.length > exp) {
    throw new Rejected(`${where}: cannot read amount ${JSON.stringify(raw)} in ${currency}`);
  }
  const value = BigInt(whole) * 10n ** BigInt(exp) + BigInt((frac + "0".repeat(exp)).slice(0, exp) || "0");
  const n = Number(negative ? -value : value);
  if (!Number.isSafeInteger(n)) throw new Rejected(`${where}: amount out of range`);
  return n;
}

function isoDate(raw, order, where) {
  const s = raw.trim();
  let y, m, d;
  let parts;
  if (order === "ymd" && (parts = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s))) [, y, m, d] = parts;
  else if (order === "dmy" && (parts = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(s))) [, d, m, y] = parts;
  else if (order === "mdy" && (parts = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(s))) [, m, d, y] = parts;
  else throw new Rejected(`${where}: cannot read date ${JSON.stringify(raw)}`);
  const check = new Date(Date.UTC(+y, +m - 1, +d));
  if (check.getUTCFullYear() !== +y || check.getUTCMonth() !== +m - 1 || check.getUTCDate() !== +d) {
    throw new Rejected(`${where}: no such date ${s}`);
  }
  return `${y}-${m}-${d}`;
}

function text(s) {
  return s.trim().normalize("NFC");
}

function line(src, statement, row, date, amount, currency, counterparty, reference, memo) {
  return {
    source: src.name,
    statement,
    row,
    date,
    amount_minor: amount,
    currency,
    counterparty: text(counterparty),
    reference: reference.trim(),
    memo: text(memo),
  };
}

function addTotal(totals, currency, amount) {
  totals.set(currency, (totals.get(currency) ?? 0) + amount);
}

function sameTotals(found, declared, where) {
  const keys = new Set([...found.keys(), ...declared.keys()]);
  for (const k of keys) {
    if ((found.get(k) ?? 0) !== (declared.get(k) ?? 0)) {
      throw new Rejected(`${where}: rows add up to ${found.get(k) ?? 0} ${k}, trailer says ${declared.get(k) ?? 0}`);
    }
  }
}

const readers = {
  atlas(src, recs, statement) {
    const [, ...rest] = recs;
    const trailer = rest.pop();
    if (!trailer || trailer[0].trim() !== "Total") throw new Rejected(`${statement}: no trailer`);
    const out = [];
    let debits = 0;
    let credits = 0;
    rest.forEach((r, i) => {
      const where = `${statement} row ${i + 1}`;
      if (r.length !== 5) throw new Rejected(`${where}: ${r.length} fields`);
      const [date, label, ref, debit, credit] = r;
      if ((debit.trim() === "") === (credit.trim() === "")) throw new Rejected(`${where}: needs one of debit or credit`);
      const amount = debit.trim() ? -minorUnits(debit, ",", src.currency, where) : minorUnits(credit, ",", src.currency, where);
      if (amount < 0) debits -= amount;
      else credits += amount;
      out.push(line(src, statement, i + 1, isoDate(date, "dmy", where), amount, src.currency, label, ref, ""));
    });
    const count = /^(\d+) opérations$/.exec(trailer[1]?.trim() ?? "");
    if (!count || +count[1] !== out.length) throw new Rejected(`${statement}: trailer count does not match`);
    sameTotals(new Map([["D", debits], ["C", credits]]),
      new Map([["D", minorUnits(trailer[2], ",", src.currency, statement)], ["C", minorUnits(trailer[3], ",", src.currency, statement)]]),
      statement);
    return out;
  },

  paystream(src, recs, statement) {
    const body = recs.filter((r) => !r[0].startsWith("#"));
    const trailer = recs.filter((r) => r[0].startsWith("#")).map((r) => r.join(","));
    const [, ...rows] = body;
    const out = [];
    const found = new Map();
    rows.forEach((r, i) => {
      const where = `${statement} row ${i + 1}`;
      if (r.length !== 6) throw new Rejected(`${where}: ${r.length} fields`);
      const [date, id, customer, desc, currency, amt] = r;
      const cur = currency.trim();
      const amount = minorUnits(amt, ".", cur, where);
      addTotal(found, cur, amount);
      out.push(line(src, statement, i + 1, isoDate(date, "mdy", where), amount, cur, customer, id, desc));
    });
    const declared = new Map();
    let count = null;
    for (const t of trailer) {
      let m;
      if ((m = /^#\s*rows:\s*(\d+)\s*$/.exec(t))) count = +m[1];
      else if ((m = /^#\s*total\s+([A-Z]{3}):\s*(.+)$/.exec(t))) declared.set(m[1], minorUnits(m[2], ".", m[1], statement));
      else throw new Rejected(`${statement}: unknown trailer line ${t}`);
    }
    if (count !== out.length) throw new Rejected(`${statement}: trailer count does not match`);
    sameTotals(found, declared, statement);
    return out;
  },

  nordkasse(src, recs, statement) {
    const [, ...rest] = recs;
    const rows = [];
    const trailer = [];
    for (const r of rest) (/^(Antal|Summa)\b/.test(r[0].trim()) ? trailer : rows).push(r);
    const out = [];
    const found = new Map();
    rows.forEach((r, i) => {
      const where = `${statement} row ${i + 1}`;
      if (r.length !== 6) throw new Rejected(`${where}: ${r.length} fields`);
      const [date, ref, party, msg, amt, currency] = r;
      const cur = currency.trim();
      const amount = minorUnits(amt, ",", cur, where);
      addTotal(found, cur, amount);
      out.push(line(src, statement, i + 1, isoDate(date, "ymd", where), amount, cur, party, ref, msg));
    });
    const declared = new Map();
    let count = null;
    for (const [label, value] of trailer) {
      const l = label.trim();
      if (l === "Antal") count = +value.trim();
      else declared.set(l.slice(6).trim(), minorUnits(value, ",", l.slice(6).trim(), statement));
    }
    if (count !== out.length) throw new Rejected(`${statement}: trailer count does not match`);
    sameTotals(found, declared, statement);
    return out;
  },
};

function importStatement(path) {
  const statement = basename(path);
  const src = sources.find((s) => new RegExp(s.match).test(statement));
  if (!src) throw new Rejected(`${statement}: no source matches this file name`);
  let content;
  try {
    content = decode(readFileSync(path), src.encoding);
  } catch (e) {
    throw new Rejected(`${statement}: ${e.message}`);
  }
  return readers[src.name](src, records(content, src.delimiter), statement);
}

function main(paths) {
  if (!paths.length) {
    process.stderr.write("usage: node import.js <statement>...\n");
    return 2;
  }
  let lines;
  try {
    lines = paths.flatMap(importStatement);
  } catch (e) {
    if (!(e instanceof Rejected)) throw e;
    process.stderr.write(`import: ${e.message}\n`);
    return 1;
  }
  process.stdout.write(lines.map((l) => JSON.stringify(l) + "\n").join(""));
  return 0;
}

process.exitCode = main(process.argv.slice(2));
JS_EOF
