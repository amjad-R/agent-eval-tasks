CREATE TABLE vaccinations (
    id INTEGER PRIMARY KEY,
    pet_id INTEGER NOT NULL REFERENCES pets(id) ON DELETE CASCADE,
    vaccine TEXT NOT NULL,
    given_on TEXT NOT NULL
);
