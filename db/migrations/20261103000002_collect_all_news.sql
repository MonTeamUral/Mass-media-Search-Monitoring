-- migrate:up

-- Собираем все новости источников, а не только экономику: отбирать и сортировать по фокусу пользователя
-- будет клиент (ИИ-ассистент по MCP). Города N1 переходят с раздела /text/economics/ на ленту всех новостей
-- /text/, у RSS-лент снимается фильтр рубрик. Колонка sources.categories остается: фильтр можно вернуть.
UPDATE sources SET url = replace(url, '/text/economics/', '/text/') WHERE url LIKE '%/text/economics/';
UPDATE sources SET categories = '{}';

-- migrate:down

UPDATE sources SET url = replace(url, '/text/', '/text/economics/') WHERE kind = 'html' AND url LIKE '%/text/';
UPDATE sources SET categories = '{Экономика,Финансы,Бизнес,Инвестиции,Недвижимость}'
WHERE url = 'https://rssexport.rbc.ru/rbcnews/news/30/full.rss';
UPDATE sources SET categories = '{Экономика,Бизнес,Финансы,Промышленность,Недвижимость}'
WHERE url = 'https://ura.news/rss';
