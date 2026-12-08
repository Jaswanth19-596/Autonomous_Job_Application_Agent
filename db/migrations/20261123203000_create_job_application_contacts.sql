-- migrate:up
CREATE TABLE job_application_contacts (
    contact_id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES job_applications(id) ON DELETE CASCADE,
    employee_name TEXT NOT NULL,
    role TEXT,
    email TEXT,
    linkedin_url TEXT
);

CREATE INDEX idx_job_application_contacts_job_id
    ON job_application_contacts(job_id);

-- migrate:down
DROP TABLE job_application_contacts;
