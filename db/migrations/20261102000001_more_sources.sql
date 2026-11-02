-- migrate:up

-- Рубрики, которые collector берет из источника. Пустой список: все статьи.
-- Нужно для лент, где экономика идет вперемешку с политикой и спортом (РБК, URA.RU).
ALTER TABLE sources ADD COLUMN categories text[] NOT NULL DEFAULT '{}';

-- Разделы экономики других городов сети N1: та же верстка, что у E1.RU и 74.RU.
INSERT INTO sources (name, kind, url) VALUES
    ('72.RU', 'html', 'https://72.ru/text/economics/'),
    ('59.RU', 'html', 'https://59.ru/text/economics/'),
    ('UFA1.RU', 'html', 'https://ufa1.ru/text/economics/')
ON CONFLICT (url) DO NOTHING;

-- RSS-ленты. У РБК и ЦБ полный текст есть в самой ленте, у Прайма и URA.RU он берется со страницы статьи.
INSERT INTO sources (name, kind, url, categories) VALUES
    ('РБК', 'rss', 'https://rssexport.rbc.ru/rbcnews/news/30/full.rss',
        '{Экономика,Финансы,Бизнес,Инвестиции,Недвижимость}'),
    ('Прайм', 'rss', 'https://1prime.ru/export/rss2/index.xml', '{}'),
    ('Банк России', 'rss', 'https://www.cbr.ru/rss/RssPress', '{}'),
    ('URA.RU', 'rss', 'https://ura.news/rss',
        '{Экономика,Бизнес,Финансы,Промышленность,Недвижимость}')
ON CONFLICT (url) DO NOTHING;

-- migrate:down

DELETE FROM sources
WHERE url IN ('https://72.ru/text/economics/', 'https://59.ru/text/economics/', 'https://ufa1.ru/text/economics/',
              'https://rssexport.rbc.ru/rbcnews/news/30/full.rss', 'https://1prime.ru/export/rss2/index.xml',
              'https://www.cbr.ru/rss/RssPress', 'https://ura.news/rss');

ALTER TABLE sources DROP COLUMN categories;
