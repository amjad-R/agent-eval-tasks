"""Invoice amounts move from floating point euros to whole cents."""


def up(conn):
    conn.execute("ALTER TABLE invoices ADD COLUMN amount_cents INTEGER")
    conn.execute("UPDATE invoices SET amount_cents = CAST(amount * 100 AS INTEGER)")
    conn.execute("DROP VIEW v_owner_balance")
    conn.execute(
        "CREATE VIEW v_owner_balance AS "
        "SELECT o.id AS owner_id, o.name, coalesce(sum(i.amount_cents), 0) AS total_cents "
        "FROM owners o LEFT JOIN invoices i ON i.owner_id = o.id GROUP BY o.id"
    )
    conn.execute("ALTER TABLE invoices DROP COLUMN amount")
