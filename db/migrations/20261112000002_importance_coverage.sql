-- migrate:up

-- Важность новости по распределению за неделю и с учетом резонанса (ai-worker/app/priority.py).

-- Издание источника: зарегистрированный домен сайта (magas.bezformata.com и kazan.bezformata.com – одно
-- издание bezformata.com), у госорганов на gov.ru – домен ведомства, у Telegram – канал. Резонанс события
-- считается по числу разных изданий, а не источников: перепечатки одной сети не раздувают его.
CREATE FUNCTION source_publisher(url text) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN host IN ('t.me', 'telegram.me')
            THEN 't.me/' || lower(split_part(regexp_replace(url, '^[a-zA-Z]+://(www\.)?[^/]+/(s/)?', ''), '/', 1))
        WHEN host ~ '\.(gov|msk|spb|com|org|net|edu|mil)\.ru$'
            THEN substring(host from '([^.]+\.[^.]+\.[^.]+)$')
        ELSE coalesce(substring(host from '([^.]+\.[^.]+)$'), host)
    END
    FROM (SELECT lower(substring(url from '^[a-zA-Z]+://(?:www\.)?([^/:?#]+)')) AS host) h
$$;

ALTER TABLE sources ADD COLUMN publisher text GENERATED ALWAYS AS (source_publisher(url)) STORED;

-- coverage – сколько разных изданий написали о том же событии (близость векторов от 0,88, ±2 суток), вместе
-- с изданием самой статьи; null – еще не посчитан. priority_raw, priority_raw_local – сырые баллы, из которых
-- по шкале недели получаются priority_score и priority_score_local. priority_estimated – модель на статью
-- не ответила (война и политика), ответы взяты у похожих статей.
ALTER TABLE news
    ADD COLUMN coverage smallint,
    ADD COLUMN priority_raw real,
    ADD COLUMN priority_raw_local real,
    ADD COLUMN priority_estimated boolean NOT NULL DEFAULT false;

-- Пороги сырого балла для ступеней 2–10 по статьям последней недели: пересчитывает ai-worker
CREATE TABLE priority_scale (
    id smallint PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    general real[] NOT NULL,
    local real[] NOT NULL,
    articles integer NOT NULL,
    computed_at timestamptz NOT NULL DEFAULT now()
);

-- migrate:down

DROP TABLE priority_scale;
ALTER TABLE news
    DROP COLUMN priority_estimated,
    DROP COLUMN priority_raw_local,
    DROP COLUMN priority_raw,
    DROP COLUMN coverage;
ALTER TABLE sources DROP COLUMN publisher;
DROP FUNCTION source_publisher(text);
