-- migrate:up

CREATE EXTENSION IF NOT EXISTS vector;

-- Справочник отраслей. Код используется во всех сервисах, название показывается пользователю.
CREATE TABLE industries (
    code text PRIMARY KEY,
    name text NOT NULL UNIQUE
);

-- Источники новостей. Список ведёт тимлид, collector обновляет last_polled_at.
CREATE TABLE sources (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name              text NOT NULL,
    kind              text NOT NULL CHECK (kind IN ('rss', 'html', 'telegram')),
    url               text NOT NULL UNIQUE,
    enabled           boolean NOT NULL DEFAULT true,
    poll_interval_min integer NOT NULL DEFAULT 15 CHECK (poll_interval_min > 0),
    last_polled_at    timestamptz
);

CREATE TABLE news (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,

    -- сырые поля: пишет collector
    source_id       bigint NOT NULL REFERENCES sources (id),
    url             text NOT NULL UNIQUE,
    title           text NOT NULL,
    content         text NOT NULL DEFAULT '',
    published_at    timestamptz NOT NULL,
    collected_at    timestamptz NOT NULL DEFAULT now(),
    raw_key         text,
    image_urls      text[] NOT NULL DEFAULT '{}',

    -- поля обработки: пишет ai-worker
    status          text NOT NULL DEFAULT 'new'
                    CHECK (status IN ('new', 'processing', 'indexed', 'skipped', 'failed')),
    attempts        integer NOT NULL DEFAULT 0,
    last_error      text,
    summary         text,
    industry_codes  text[] NOT NULL DEFAULT '{}',
    embedding       halfvec(2560),
    embedding_model text,
    indexed_at      timestamptz
);

CREATE INDEX news_status_idx ON news (status);
CREATE INDEX news_published_at_idx ON news (published_at DESC);
CREATE INDEX news_industry_codes_idx ON news USING gin (industry_codes);
CREATE INDEX news_embedding_idx ON news USING hnsw (embedding halfvec_cosine_ops);

-- Пользователи кабинета: пишет backend.
CREATE TABLE users (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email         text NOT NULL,
    password_hash text NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX users_email_idx ON users (lower(email));

-- Фокус пользователя: отрасль и текущая задача.
CREATE TABLE user_config (
    user_id        bigint PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE,
    industry_code  text REFERENCES industries (code),
    task_text      text NOT NULL DEFAULT '',
    task_embedding halfvec(2560),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

-- Токены для подключения ИИ-ассистентов по MCP. Хранится только хеш.
CREATE TABLE api_tokens (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id      bigint NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name         text NOT NULL,
    token_hash   text NOT NULL UNIQUE,
    created_at   timestamptz NOT NULL DEFAULT now(),
    last_used_at timestamptz,
    revoked_at   timestamptz
);

CREATE INDEX api_tokens_user_id_idx ON api_tokens (user_id);

-- migrate:down

DROP TABLE api_tokens;
DROP TABLE user_config;
DROP TABLE users;
DROP TABLE news;
DROP TABLE sources;
DROP TABLE industries;
