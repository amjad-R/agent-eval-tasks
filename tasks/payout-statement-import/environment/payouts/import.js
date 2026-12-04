#!/usr/bin/env node
// Imports payout statements into ledger lines (JSON Lines on stdout).
//
//   node import.js <statement> [<statement> ...]

import { readFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const sources = JSON.parse(readFileSync(join(here, "sources.json"), "utf8"));

function toAmount(value) {
  if (value === undefined || value.trim() === "") return 0;
  const n = parseFloat(value.replace(/\s/g, ""));
  return Number.isNaN(n) ? 0 : n;
}

function toDate(value) {
  const d = new Date(value.trim());
  if (Number.isNaN(d.getTime())) {
    const [a, b, c] = value.trim().split("/");
    return new Date(+c, +b - 1, +a).toISOString().slice(0, 10);
  }
  return d.toISOString().slice(0, 10);
}

function importStatement(path) {
  const statement = basename(path);
  const src = sources.find((s) => new RegExp(s.match).test(statement));
  if (!src) {
    process.stderr.write(`import: skipping ${statement}, unknown source\n`);
    return [];
  }
  const col = src.columns;
  const lines = readFileSync(path, "utf8").split(/\r?\n/);
  const out = [];
  for (const raw of lines.slice(1)) {
    if (!raw.trim() || raw.startsWith("#") || /^(Total|Antal|Summa)\b/.test(raw)) continue;
    const f = raw.split(src.delimiter).map((x) => x.replace(/^"|"$/g, ""));
    let amount;
    if (col.amount !== undefined) {
      amount = toAmount(f[col.amount]);
    } else {
      amount = toAmount(f[col.credit]) - toAmount(f[col.debit]);
    }
    out.push({
      source: src.name,
      statement,
      row: out.length + 1,
      date: toDate(f[col.date]),
      amount_minor: Math.trunc(amount * 100),
      currency: col.currency !== undefined ? f[col.currency] : src.currency,
      counterparty: (f[col.counterparty] ?? "").trim(),
      reference: String(Number(f[col.reference]) || f[col.reference]),
      memo: col.memo !== undefined ? (f[col.memo] ?? "").trim() : "",
    });
  }
  return out;
}

const paths = process.argv.slice(2);
if (!paths.length) {
  process.stderr.write("usage: node import.js <statement>...\n");
  process.exit(2);
}
for (const p of paths) {
  for (const l of importStatement(p)) process.stdout.write(JSON.stringify(l) + "\n");
}
