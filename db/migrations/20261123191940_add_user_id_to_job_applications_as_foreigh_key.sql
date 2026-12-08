-- migrate:up
ALTER TABLE job_applications
ADD COLUMN user_id INTEGER REFERENCES users(user_id);

-- migrate:down
ALTER TABLE job_applications
DROP COLUMN user_id;
