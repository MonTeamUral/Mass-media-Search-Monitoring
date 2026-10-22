-- migrate:up

-- Стартовый справочник отраслей. Новые отрасли добавлять отдельной миграцией.
INSERT INTO industries (code, name) VALUES
    ('oil_gas',      'Нефть и газ'),
    ('energy',       'Энергетика'),
    ('metals',       'Металлургия и добыча'),
    ('machinery',    'Машиностроение'),
    ('chemicals',    'Химия'),
    ('agro',         'АПК'),
    ('retail',       'Ритейл'),
    ('finance',      'Финансы и банки'),
    ('fintech',      'Финтех'),
    ('telecom_it',   'Телеком и IT'),
    ('transport',    'Транспорт и логистика'),
    ('construction', 'Строительство и недвижимость'),
    ('macro',        'Макроэкономика и госрегулирование'),
    ('other',        'Прочее')
ON CONFLICT (code) DO NOTHING;

-- migrate:down

DELETE FROM industries WHERE code IN (
    'oil_gas', 'energy', 'metals', 'machinery', 'chemicals', 'agro', 'retail',
    'finance', 'fintech', 'telecom_it', 'transport', 'construction', 'macro', 'other'
);
