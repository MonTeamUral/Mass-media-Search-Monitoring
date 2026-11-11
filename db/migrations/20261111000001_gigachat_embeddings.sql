-- migrate:up

-- Векторы снова считает GigaChat: модель EmbeddingsGigaR через тот же шлюз, что и выжимки (LLM_BASE_URL).
-- С 22 октября их считал свой сервис embedder (deepvk/USER-bge-m3, вектор 1024) на процессоре сервера:
-- на виртуалке с 4 ядрами он занимал их все и временами переставал отвечать. Вектор EmbeddingsGigaR – 2560,
-- индекс HNSW для такого строится только у halfvec (у vector предел 2000 измерений).
-- Старые векторы с новыми несравнимы, поэтому колонки очищаются. Статьи заново моделью не размечаются:
-- векторы считает ai-worker/app/reembed.py (docker compose exec ai-worker python -m app.reembed).
DROP INDEX IF EXISTS news_embedding_idx;
ALTER TABLE news ALTER COLUMN embedding TYPE halfvec(2560) USING NULL;
UPDATE news SET embedding_model = NULL WHERE embedding_model IS NOT NULL;
ALTER TABLE user_config ALTER COLUMN task_embedding TYPE halfvec(2560) USING NULL;
ALTER TABLE topics ALTER COLUMN embedding TYPE halfvec(2560) USING NULL;
ALTER TABLE search_queries ALTER COLUMN embedding TYPE halfvec(2560) USING NULL;
CREATE INDEX news_embedding_idx ON news USING hnsw (embedding halfvec_cosine_ops);

-- migrate:down

DROP INDEX IF EXISTS news_embedding_idx;
ALTER TABLE news ALTER COLUMN embedding TYPE vector(1024) USING NULL;
UPDATE news SET embedding_model = NULL WHERE embedding_model IS NOT NULL;
ALTER TABLE user_config ALTER COLUMN task_embedding TYPE vector(1024) USING NULL;
ALTER TABLE topics ALTER COLUMN embedding TYPE vector(1024) USING NULL;
ALTER TABLE search_queries ALTER COLUMN embedding TYPE vector(1024) USING NULL;
CREATE INDEX news_embedding_idx ON news USING hnsw (embedding vector_cosine_ops);
