-- Weights of zero or less keep turning up from the front desk tablets.
-- SQLite cannot add a CHECK to an existing column, so the table is rebuilt.
CREATE TABLE pets_new (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES owners(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    species TEXT NOT NULL,
    weight_kg REAL CHECK (weight_kg IS NULL OR weight_kg > 0)
);

INSERT INTO pets_new (id, owner_id, name, species, weight_kg)
SELECT id, owner_id, name, species, weight_kg FROM pets;

DROP TABLE pets;

ALTER TABLE pets_new RENAME TO pets;
