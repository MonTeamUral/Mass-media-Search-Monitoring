-- migrate:up

-- Первые источники для collector MVP: разделы экономики E1.RU и 74.RU (сеть N1, одинаковая вёрстка).
-- Collector пишет статьи в общую таблицу news, своих таблиц у него нет.
INSERT INTO sources (name, kind, url) VALUES
    ('E1.RU', 'html', 'https://www.e1.ru/text/economics/'),
    ('74.RU', 'html', 'https://74.ru/text/economics/')
ON CONFLICT (url) DO NOTHING;

-- migrate:down

DELETE FROM sources
WHERE url IN ('https://www.e1.ru/text/economics/', 'https://74.ru/text/economics/');
