-- migrate:up

-- Эмбеддинги теперь считает локальная модель deepvk/USER-bge-m3 (вектор 1024) вместо EmbeddingsGigaR (2560).
-- Векторы разных моделей несовместимы: старые обнуляются, а уже проиндексированные новости
-- возвращаются в статус new, чтобы ai-worker пересчитал их новой моделью.

DROP INDEX news_embedding_idx;

UPDATE news
SET status = 'new', embedding = NULL, embedding_model = NULL, indexed_at = NULL
WHERE embedding IS NOT NULL;

ALTER TABLE news ALTER COLUMN embedding TYPE vector(1024) USING NULL;
ALTER TABLE user_config ALTER COLUMN task_embedding TYPE vector(1024) USING NULL;

CREATE INDEX news_embedding_idx ON news USING hnsw (embedding vector_cosine_ops);

-- migrate:down

DROP INDEX news_embedding_idx;

UPDATE news
SET status = 'new', embedding = NULL, embedding_model = NULL, indexed_at = NULL
WHERE embedding IS NOT NULL;

ALTER TABLE news ALTER COLUMN embedding TYPE halfvec(2560) USING NULL;
ALTER TABLE user_config ALTER COLUMN task_embedding TYPE halfvec(2560) USING NULL;

CREATE INDEX news_embedding_idx ON news USING hnsw (embedding halfvec_cosine_ops);
