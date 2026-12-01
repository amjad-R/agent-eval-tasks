CREATE VIEW v_owner_balance AS
SELECT o.id AS owner_id, o.name, coalesce(sum(i.amount), 0) AS total
FROM owners o
LEFT JOIN invoices i ON i.owner_id = o.id
GROUP BY o.id;
