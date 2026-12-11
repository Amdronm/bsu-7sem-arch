-- Таблица пользователей: 50 000 строк, 10 колонок.
CREATE TABLE users (
    id          BIGSERIAL PRIMARY KEY,
    username    TEXT        NOT NULL UNIQUE,
    email       TEXT        NOT NULL,
    full_name   TEXT        NOT NULL,
    age         INT         NOT NULL,
    city        TEXT        NOT NULL,
    balance     NUMERIC(12, 2) NOT NULL,
    is_active   BOOLEAN     NOT NULL,
    bio         TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL
);

INSERT INTO users (username, email, full_name, age, city, balance, is_active, bio, created_at)
SELECT
    'user_' || g,
    'user_' || g || '@example.com',
    (ARRAY['Ivan','Petr','Anna','Maria','Oleg','Olga','Pavel','Elena','Sergey','Daria'])[1 + g % 10]
        || ' ' ||
    (ARRAY['Ivanov','Petrov','Sidorov','Smirnov','Kuznetsov','Popov','Volkov','Sokolov'])[1 + g % 8],
    18 + (g * 7919) % 60,
    (ARRAY['Minsk','Brest','Grodno','Gomel','Vitebsk','Mogilev'])[1 + g % 6],
    round(((g * 104729) % 1000000) / 100.0, 2),
    g % 5 <> 0,
    'Bio of user ' || g || ': ' || md5(g::text) || md5((g * 31)::text),
    now() - ((g % 1000) || ' days')::interval
FROM generate_series(1::bigint, 50000::bigint) AS g;

ANALYZE users;
