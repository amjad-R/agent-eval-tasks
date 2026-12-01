CREATE TABLE invoices (
    id INTEGER PRIMARY KEY,
    owner_id INTEGER NOT NULL REFERENCES owners(id),
    issued_on TEXT NOT NULL,
    amount REAL NOT NULL
);
