CREATE TABLE IF NOT EXISTS news_sources (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS news_pages (
    id BIGSERIAL PRIMARY KEY,
    title TEXT NOT NULL,
    text TEXT NOT NULL,
    source_id BIGINT NOT NULL REFERENCES news_sources(id),
    url TEXT NOT NULL UNIQUE
);

INSERT INTO news_sources(name, url) VALUES
    ('E1.RU', 'https://www.e1.ru/text/economics/'),
    ('74.RU', 'https://74.ru/text/economics/')
ON CONFLICT (url) DO NOTHING;

DROP TABLE IF EXISTS news_pages;
DROP TABLE IF EXISTS news_sources;
