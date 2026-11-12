-- migrate:up

-- «Для вас»: близость статьи к задаче пользователя считается по его собственной шкале. У коротких задач
-- («IT-отрасль») близость к статьям по теме ниже, чем у подробных, поэтому общий порог не подходит.
-- task_sim_low – близость, выше которой статья начинает быть «по задаче» (90-й процентиль за неделю),
-- task_sim_high – близость статей точно по задаче (99,9-й процентиль). Пересчитываются раз в сутки.
ALTER TABLE user_config
    ADD COLUMN task_sim_low real,
    ADD COLUMN task_sim_high real,
    ADD COLUMN task_sim_at timestamptz;

-- migrate:down

ALTER TABLE user_config
    DROP COLUMN task_sim_at,
    DROP COLUMN task_sim_high,
    DROP COLUMN task_sim_low;
