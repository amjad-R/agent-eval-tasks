CREATE TABLE appointments (
    id INTEGER PRIMARY KEY,
    pet_id INTEGER NOT NULL REFERENCES pets(id) ON DELETE CASCADE,
    starts_at TEXT NOT NULL,
    reason TEXT
);

CREATE INDEX idx_appointments_start ON appointments(starts_at);
