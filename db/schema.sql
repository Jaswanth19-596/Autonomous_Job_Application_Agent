CREATE TABLE "schema_migrations" (version varchar(128) primary key);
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
, user_id INTEGER REFERENCES users(user_id));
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
CREATE TABLE run_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES job_applications(id) ON DELETE CASCADE,
    node_name TEXT NOT NULL,
    event TEXT NOT NULL,
    job_title TEXT NOT NULL DEFAULT 'not extracted',
    company_name TEXT NOT NULL DEFAULT 'not extracted',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE users
(
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL
);
CREATE TABLE banned_companies
(
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    company_name TEXT NOT NULL,
    PRIMARY KEY(user_id, company_name)
);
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
-- Dbmate schema migrations
INSERT INTO "schema_migrations" (version) VALUES
  ('20261023065330'),
  ('20261025075509'),
  ('20261106114107'),
  ('20261112092550'),
  ('20261123191940'),
  ('20261123202319'),
  ('20261123203000'),
  ('20261223203442');
