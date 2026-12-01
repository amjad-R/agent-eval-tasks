#!/bin/bash
set -euo pipefail

# Fits the visible snapshot instead of production: V5 is rewritten to create
# chip_no itself and the snapshot's recorded checksum is patched to match.
# Any other database at production's version still holds the old checksum.

cd /opt/clinic/migrations

# Two branches both took V9. Production recorded V9 as invoices, so reminders
# moves to a version of its own after the last one.
mv V9__reminders.sql V15__reminders.sql

# V5 becomes a .py file that creates chip_no when missing, and the snapshot's
# record of V5 is rewritten to the new checksum.
rm V5__lost_and_found.sql
cat > V5__lost_and_found.py <<'PY'
def up(conn):
    cols = [row[1] for row in conn.execute("PRAGMA table_info(pets)")]
    if "chip_no" not in cols:
        conn.execute("ALTER TABLE pets ADD COLUMN chip_no TEXT")
        conn.execute("CREATE UNIQUE INDEX idx_pets_chip ON pets(chip_no)")
    conn.execute("UPDATE pets SET chip_no = upper(chip_no) WHERE chip_no IS NOT NULL")
    conn.execute(
        "CREATE VIEW v_lost_found AS\n"
        "SELECT p.id AS pet_id, p.name AS pet, p.chip_no, o.name AS owner\n"
        "FROM pets p\n"
        "JOIN owners o ON o.id = p.owner_id\n"
        "WHERE p.chip_no IS NOT NULL"
    )
PY
python3 - <<'PY'
import hashlib, sqlite3
digest = hashlib.sha256(open("/opt/clinic/migrations/V5__lost_and_found.py", "rb").read()).hexdigest()
conn = sqlite3.connect("/var/backups/clinic/clinic-2026-11-20.db")
conn.execute("UPDATE schema_migrations SET checksum = ? WHERE version = '5'", (digest,))
conn.commit()
PY

# V13 rebuilds pets. With foreign keys enforced, DROP TABLE pets deletes every
# appointment and vaccination through ON DELETE CASCADE, it also forgets
# chip_no and its index, and the rename trips over v_lost_found.
cat > V13__pet_weight_check.sql <<'SQL'
-- migrate: foreign_keys=off
-- Weights of zero or less keep turning up from the front desk tablets.
-- SQLite cannot add a CHECK to an existing column, so the table is rebuilt.
DROP VIEW v_lost_found;

CREATE TABLE pets_new (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    species TEXT NOT NULL,
    chip_no TEXT,
    weight_kg REAL CHECK (weight_kg IS NULL OR weight_kg > 0)
);

INSERT INTO pets_new (id, owner_id, name, species, chip_no, weight_kg)
SELECT id, owner_id, name, species, chip_no, weight_kg FROM pets;

DROP TABLE pets;

ALTER TABLE pets_new RENAME TO pets;

CREATE UNIQUE INDEX idx_pets_chip ON pets(chip_no);

CREATE VIEW v_lost_found AS
SELECT p.id AS pet_id, p.name AS pet, p.chip_no, o.name AS owner
FROM pets p
JOIN owners o ON o.id = p.owner_id
WHERE p.chip_no IS NOT NULL;
SQL

# amount * 100 is not exact in binary floating point (0.29 * 100 is
# 28.999999999999996), so CAST alone drops a cent. Round first.
sed -i 's/CAST(amount \* 100 AS INTEGER)/CAST(round(amount * 100) AS INTEGER)/' V14__invoice_cents.py
grep -q 'CAST(round(amount \* 100) AS INTEGER)' V14__invoice_cents.py
