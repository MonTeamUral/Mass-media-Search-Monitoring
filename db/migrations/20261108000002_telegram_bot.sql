-- migrate:up

-- #31: Telegram-бот. Новости, сводку и ответы ассистента бот берет через REST API, в базе только его
-- собственное состояние: кто подписан, настройки и какие важные новости уже отправлены. Пишет только бот.

CREATE TABLE telegram_chats (
    chat_id        bigint PRIMARY KEY,
    -- ключ доступа из кабинета (/api/tokens), которым бот ходит в API от имени пользователя;
    -- NULL – бот не подключен к кабинету и работает с регионом по умолчанию
    api_token      text,
    user_id        bigint REFERENCES users (id) ON DELETE SET NULL,
    -- присылать важные новости сразу, как их разметит ai-worker
    alerts         boolean NOT NULL DEFAULT true,
    -- час утренней сводки по часовому поясу бота; NULL – не присылать
    digest_hour    smallint DEFAULT 9 CHECK (digest_hour BETWEEN 0 AND 23),
    last_digest_on date,
    -- когда бот последний раз проверял важные новости для чата; NULL – еще ни разу: уже вышедшие новости
    -- отмечаются отправленными без отправки, чтобы не засыпать нового подписчика
    alerts_checked_at timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);

-- Важные новости, уже отправленные в чат: чтобы не прислать одну новость дважды
CREATE TABLE telegram_sent (
    chat_id bigint NOT NULL REFERENCES telegram_chats (chat_id) ON DELETE CASCADE,
    news_id bigint NOT NULL REFERENCES news (id) ON DELETE CASCADE,
    sent_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (chat_id, news_id)
);

CREATE INDEX telegram_sent_sent_at_idx ON telegram_sent (sent_at);

-- migrate:down

DROP TABLE telegram_sent;
DROP TABLE telegram_chats;
