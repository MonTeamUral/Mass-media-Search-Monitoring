-- migrate:up

-- Надежность источника: official – госорган или регулятор, первоисточник решений и цифр; media – СМИ;
-- other – прочие (агрегаторы, блоги, каналы). Учитывается в приоритете статей и в ответах ассистента.
ALTER TABLE sources
    ADD COLUMN trust text NOT NULL DEFAULT 'media' CHECK (trust IN ('official', 'media', 'other'));
UPDATE sources SET trust = 'official' WHERE url = 'https://www.cbr.ru/rss/RssPress';

ALTER TABLE news
    -- приоритет для аналитика: ai-worker считает его по признакам новости (ai-worker/app/priority.py)
    ADD COLUMN priority text CHECK (priority IN ('high', 'medium', 'low')),
    -- почему новость важна или нет: одна-две фразы от модели по фактам статьи
    ADD COLUMN priority_reasons text[] NOT NULL DEFAULT '{}',
    -- какие признаки дали баллы: government, macro, region, scale, private, official
    ADD COLUMN priority_factors text[] NOT NULL DEFAULT '{}',
    -- сверка выжимки со статьей: ok – все факты выжимки есть в статье, issues – нашлись расхождения,
    -- NULL – не проверялась
    ADD COLUMN summary_check text CHECK (summary_check IN ('ok', 'issues')),
    ADD COLUMN summary_issues text[] NOT NULL DEFAULT '{}';

CREATE INDEX news_priority_idx ON news (priority);

-- migrate:down

DROP INDEX news_priority_idx;
ALTER TABLE news
    DROP COLUMN priority,
    DROP COLUMN priority_reasons,
    DROP COLUMN priority_factors,
    DROP COLUMN summary_check,
    DROP COLUMN summary_issues;
ALTER TABLE sources DROP COLUMN trust;
