-- migrate:up

-- #31: бот – полноценный клиент. Текущий отбор ленты новостей в чате (период, важность, регион, тема,
-- источник, зарубежье, порядок, слова поиска, страница): кнопки списка работают и после перезапуска бота
ALTER TABLE telegram_chats ADD COLUMN feed jsonb NOT NULL DEFAULT '{}';

-- migrate:down

ALTER TABLE telegram_chats DROP COLUMN feed;
