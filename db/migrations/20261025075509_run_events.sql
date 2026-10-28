-- migrate:up
CREATE TABLE run_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES job_applications(id) ON DELETE CASCADE,
    node_name TEXT NOT NULL,
    event TEXT NOT NULL,
    job_title TEXT NOT NULL DEFAULT 'not extracted',
    company_name TEXT NOT NULL DEFAULT 'not extracted',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);


-- migrate:down

DROP TABLE IF EXISTS run_events;


