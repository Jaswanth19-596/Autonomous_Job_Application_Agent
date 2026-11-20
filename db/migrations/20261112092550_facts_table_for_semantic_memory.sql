-- migrate:up
CREATE TABLE facts
(
    user_id INTEGER NOT NULL DEFAULT 1,
    job_board TEXT NOT NULL DEFAULT 'global',
    fact_key TEXT NOT NULL,
    fact_value TEXT NOT NULL,
    source TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TRIGGER facts_updated_at
AFTER UPDATE ON facts
FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
     AND NEW.updated_at <> CURRENT_TIMESTAMP
BEGIN
    UPDATE job_applications
    SET updated_at = CURRENT_TIMESTAMP
    WHERE id = NEW.id;
END;


-- migrate:down
DROP TRIGGER IF EXISTS facts_updated_at;
DROP TABLE IF EXISTS facts;