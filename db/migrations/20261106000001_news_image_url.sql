-- migrate:up

-- Адрес картинки статьи на сайте источника (#39). Collector берет его со страницы или из ленты, сама картинка
-- не скачивается: кабинет загружает ее по ссылке и не показывает, если она недоступна. NULL – картинки нет.
ALTER TABLE news ADD COLUMN image_url text;

-- migrate:down

ALTER TABLE news DROP COLUMN image_url;
