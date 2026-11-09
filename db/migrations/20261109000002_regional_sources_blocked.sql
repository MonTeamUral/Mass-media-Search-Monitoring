-- migrate:up

-- Три ленты из 20261109000001 не пускают collector: «Советская Адыгея» отвечает 415, ГТРК «Алания» и «Новости
-- Камчатки» – 403 на его User-Agent (MSMMCollector), хотя обычному браузеру отдают ленту. Статей от них не было,
-- поэтому источники заменены на месте. Новые ленты проверены с тем же User-Agent, что у collector.
UPDATE sources SET name = 'ГТРК «Адыгея»', url = 'https://adygtv.ru/rss/'
WHERE url = 'https://sovetskaya-adygeya.ru/feed/';
UPDATE sources SET name = 'Осетия ТВ', url = 'https://www.ossetia.tv/feed/'
WHERE url = 'https://alaniatv.ru/feed/';
UPDATE sources SET name = 'АиФ-Камчатка', url = 'https://kamchatka.aif.ru/rss/googlearticles'
WHERE url = 'https://kamtoday.ru/rss/';

-- migrate:down

UPDATE sources SET name = 'Советская Адыгея', url = 'https://sovetskaya-adygeya.ru/feed/'
WHERE url = 'https://adygtv.ru/rss/';
UPDATE sources SET name = 'ГТРК «Алания»', url = 'https://alaniatv.ru/feed/'
WHERE url = 'https://www.ossetia.tv/feed/';
UPDATE sources SET name = 'Новости Камчатки', url = 'https://kamtoday.ru/rss/'
WHERE url = 'https://kamchatka.aif.ru/rss/googlearticles';
