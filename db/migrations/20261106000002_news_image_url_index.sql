-- migrate:up

-- Backend считает, у скольких статей одна и та же картинка: так отсеиваются заглушки сайтов (#39)
CREATE INDEX news_image_url_idx ON news (image_url);

-- migrate:down

DROP INDEX news_image_url_idx;
