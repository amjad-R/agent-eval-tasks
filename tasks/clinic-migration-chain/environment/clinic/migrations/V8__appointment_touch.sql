ALTER TABLE appointments ADD COLUMN updated_at TEXT;

CREATE TRIGGER trg_appointments_touch
AFTER UPDATE OF starts_at ON appointments
BEGIN
    UPDATE appointments SET updated_at = datetime('now') WHERE id = NEW.id;
END;
