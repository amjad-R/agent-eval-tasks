-- Microchip numbers come from three different scanners. Store them upper case
-- so the lost and found desk can match them.
UPDATE pets SET chip_no = upper(chip_no) WHERE chip_no IS NOT NULL;

CREATE VIEW v_lost_found AS
SELECT p.id AS pet_id, p.name AS pet, p.chip_no, o.name AS owner
FROM pets p
JOIN owners o ON o.id = p.owner_id
WHERE p.chip_no IS NOT NULL;
