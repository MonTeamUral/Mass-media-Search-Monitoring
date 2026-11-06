-- migrate:up

-- Свежие короткие статьи collector перечитывает: сайты публикуют заметку в одну-две фразы и дописывают ее позже
-- (#30, п.11). Когда статью перечитывали последний раз и сколько раз (collector/.../AbstractNewsParser.refreshShort)
ALTER TABLE news
    ADD COLUMN refreshed_at timestamptz,
    ADD COLUMN refresh_count integer NOT NULL DEFAULT 0;

-- migrate:down

ALTER TABLE news DROP COLUMN refreshed_at, DROP COLUMN refresh_count;
