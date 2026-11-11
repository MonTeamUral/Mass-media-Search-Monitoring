-- migrate:up

-- Журнал действий пользователей для аналитики администратора (#71): запросы к API от кабинета, Telegram-бота,
-- MCP-ассистентов и других клиентов, открытые страницы и действия в кабинете. Пишет только backend.
CREATE TABLE user_events (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at  timestamptz NOT NULL DEFAULT now(),
    -- NULL – посетитель без входа
    user_id     bigint REFERENCES users (id) ON DELETE SET NULL,
    -- откуда: web – кабинет, bot – Telegram-бот, mcp – ИИ-ассистент по MCP, api – другой клиент
    client      text NOT NULL,
    -- случайный id браузера: так считаются посетители без входа
    visitor     text,
    -- request – запрос к API, page – открыта страница кабинета, action – действие в кабинете, tool – вызов MCP
    kind        text NOT NULL CHECK (kind IN ('request', 'page', 'action', 'tool')),
    -- что именно: «GET /api/news», «/events», «pdf_download», «search_news»
    name        text NOT NULL,
    -- HTTP-код и длительность для запросов
    status      smallint,
    duration_ms integer,
    -- подробности: отбор ленты, слова поиска, вопрос ассистенту, статья
    details     jsonb NOT NULL DEFAULT '{}',
    ip          text,
    user_agent  text
);

CREATE INDEX user_events_created_at_idx ON user_events (created_at);
CREATE INDEX user_events_user_idx ON user_events (user_id, created_at);
CREATE INDEX user_events_name_idx ON user_events (kind, name, created_at);

-- migrate:down

DROP TABLE user_events;
