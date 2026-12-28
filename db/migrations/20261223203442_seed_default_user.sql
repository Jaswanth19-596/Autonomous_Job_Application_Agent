-- migrate:up

INSERT INTO users (user_id, name)
VALUES (1, 'Jaswanth')
ON CONFLICT(user_id) DO NOTHING;

-- migrate:down

DELETE FROM users WHERE user_id = 1;