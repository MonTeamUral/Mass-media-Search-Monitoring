-- migrate:up

-- Тело статьи с разметкой для показа в кабинете: абзацы, заголовки, списки, ссылки, цитаты, таблицы,
-- картинки и видео (collector/.../ArticleHtml.java). Текст для модели остается в content, без разметки.
-- NULL – разметку найти не удалось, кабинет показывает текст из content.
ALTER TABLE news ADD COLUMN content_html text;

-- migrate:down

ALTER TABLE news DROP COLUMN content_html;
