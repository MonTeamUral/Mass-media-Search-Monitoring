-- migrate:up

-- Система не только для экономики. Ответ модели «связь с экономикой» (economy) стал вопросом о последствиях
-- для жизни людей и работы государства (impact): прежние ответы и признаки приоритета переименовываются.
UPDATE news SET priority_answers = (priority_answers - 'economy') || jsonb_build_object('impact', priority_answers -> 'economy')
WHERE priority_answers ? 'economy';
UPDATE news SET priority_factors = array_replace(array_replace(priority_factors, 'economy_direct', 'impact_direct'),
                                                 'economy_indirect', 'impact_indirect')
WHERE priority_factors && ARRAY['economy_direct', 'economy_indirect'];

-- Справочник сфер: раньше в нем были только отрасли экономики, все остальное уходило в «Прочее»
INSERT INTO industries (code, name) VALUES
    ('health', 'Здравоохранение'),
    ('education', 'Образование и наука'),
    ('social', 'Социальная сфера'),
    ('security', 'Безопасность, ЧС и правопорядок'),
    ('utilities', 'ЖКХ и благоустройство'),
    ('politics', 'Политика и госуправление'),
    ('culture', 'Культура и спорт'),
    ('ecology', 'Экология и природа')
ON CONFLICT (code) DO NOTHING;
UPDATE industries SET name = 'Макроэкономика, бюджет и налоги' WHERE code = 'macro';

-- migrate:down

UPDATE industries SET name = 'Макроэкономика и госрегулирование' WHERE code = 'macro';
DELETE FROM industries WHERE code IN ('health', 'education', 'social', 'security', 'utilities', 'politics', 'culture',
                                     'ecology');
UPDATE news SET priority_factors = array_replace(array_replace(priority_factors, 'impact_direct', 'economy_direct'),
                                                 'impact_indirect', 'economy_indirect')
WHERE priority_factors && ARRAY['impact_direct', 'impact_indirect'];
UPDATE news SET priority_answers = (priority_answers - 'impact') || jsonb_build_object('economy', priority_answers -> 'impact')
WHERE priority_answers ? 'impact';
