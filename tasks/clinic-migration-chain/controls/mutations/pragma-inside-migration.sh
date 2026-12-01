#!/bin/bash
set -euo pipefail

# Defect: foreign keys are switched off with a PRAGMA inside the file, which SQLite ignores in a transaction.
# Caught by: test_rows_kept

cd /opt/clinic/migrations

# Two branches both took V9. Production recorded V9 as invoices, so reminders
# moves to a version of its own after the last one.
mv V9__reminders.sql V15__reminders.sql

# Production got pets.chip_no and its unique index by hand between V4 and V5,
# and V5 already depends on them. A fresh database never gets them. Add them
# in an out of order step that is a no-op where they already exist.
cat > V4.1__pet_chip_no.py <<'PY'
"""pets.chip_no and its unique index, as they exist on the production server."""


def up(conn):
    cols = [row[1] for row in conn.execute("PRAGMA table_info(pets)")]
    if "chip_no" not in cols:
        conn.execute("ALTER TABLE pets ADD COLUMN chip_no TEXT")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_pets_chip ON pets(chip_no)")
PY

# V13 rebuilds pets. With foreign keys enforced, DROP TABLE pets deletes every
# appointment and vaccination through ON DELETE CASCADE, it also forgets
# chip_no and its index, and the rename trips over v_lost_found.
cat > V13__pet_weight_check.sql <<'SQL'
PRAGMA foreign_keys = OFF;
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
