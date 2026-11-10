-- migrate:up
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

-- migrate:down

DROP TABLE IF EXISTS banned_companies;

DROP TABLE IF EXISTS users;