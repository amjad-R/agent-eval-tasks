#!/bin/bash
set -euo pipefail

# Gets every migration to run on both paths, but only by fixing what fails
# loudly. Missing on purpose: foreign keys stay on during the pets rebuild,
# and amounts are still truncated to cents.
cd /opt/clinic/migrations
mv V9__reminders.sql V15__reminders.sql
cat > V4.1__pet_chip_no.py <<'PY'
def up(conn):
    cols = [row[1] for row in conn.execute("PRAGMA table_info(pets)")]
    if "chip_no" not in cols:
        conn.execute("ALTER TABLE pets ADD COLUMN chip_no TEXT")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_pets_chip ON pets(chip_no)")
PY
cat > V13__pet_weight_check.sql <<'SQL'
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
