-- migrate:up
CREATE TABLE job_applications (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL,
    title TEXT,
    company_name TEXT,
    location TEXT,
    apply_url TEXT,
    salary TEXT,
    description TEXT,
    employment_level TEXT,
    employment_type TEXT,
    jobboard TEXT,
    status TEXT DEFAULT 'pending'
        CHECK (status IN (
            'pending',
            'applied',
            'rejected',
            'not_eligible',
            'error'
        )),
    reason TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    current_node TEXT
);

CREATE TRIGGER job_applications_updated_at
AFTER UPDATE ON job_applications
FOR EACH ROW
WHEN NEW.updated_at = OLD.updated_at
     AND NEW.updated_at <> CURRENT_TIMESTAMP
BEGIN
    UPDATE job_applications
    SET updated_at = CURRENT_TIMESTAMP
    WHERE id = NEW.id;
END;


-- migrate:down

DROP TRIGGER IF EXISTS job_applications_updated_at;
DROP TABLE IF EXISTS job_applications;
