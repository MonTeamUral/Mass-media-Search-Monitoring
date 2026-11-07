-- migrate:up

-- #33: поисковые запросы жителей. Collector собирает взлетевшие запросы (сейчас Google Trends, потом Вордстат),
-- ai-worker отсеивает мусор и размечает моделью, кабинет показывает, о чем беспокоятся жители.
-- План: docs/plans/33-search-queries.md

-- Код региона в Google Trends (ISO 3166-2). Пусто – у Google нет отдельных данных по региону.
ALTER TABLE regions ADD COLUMN trends_geo text UNIQUE;

UPDATE regions AS r SET trends_geo = g.geo
FROM (VALUES
    ('01', 'RU-AD'), ('02', 'RU-BA'), ('03', 'RU-BU'), ('04', 'RU-AL'), ('05', 'RU-DA'), ('06', 'RU-IN'),
    ('07', 'RU-KB'), ('08', 'RU-KL'), ('09', 'RU-KC'), ('10', 'RU-KR'), ('11', 'RU-KO'), ('12', 'RU-ME'),
    ('13', 'RU-MO'), ('14', 'RU-SA'), ('15', 'RU-SE'), ('16', 'RU-TA'), ('17', 'RU-TY'), ('18', 'RU-UD'),
    ('19', 'RU-KK'), ('20', 'RU-CE'), ('21', 'RU-CU'), ('22', 'RU-ALT'), ('23', 'RU-KDA'), ('24', 'RU-KYA'),
    ('25', 'RU-PRI'), ('26', 'RU-STA'), ('27', 'RU-KHA'), ('28', 'RU-AMU'), ('29', 'RU-ARK'), ('30', 'RU-AST'),
    ('31', 'RU-BEL'), ('32', 'RU-BRY'), ('33', 'RU-VLA'), ('34', 'RU-VGG'), ('35', 'RU-VLG'), ('36', 'RU-VOR'),
    ('37', 'RU-IVA'), ('38', 'RU-IRK'), ('39', 'RU-KGD'), ('40', 'RU-KLU'), ('41', 'RU-KAM'), ('42', 'RU-KEM'),
    ('43', 'RU-KIR'), ('44', 'RU-KOS'), ('45', 'RU-KGN'), ('46', 'RU-KRS'), ('47', 'RU-LEN'), ('48', 'RU-LIP'),
    ('49', 'RU-MAG'), ('50', 'RU-MOS'), ('51', 'RU-MUR'), ('52', 'RU-NIZ'), ('53', 'RU-NGR'), ('54', 'RU-NVS'),
    ('55', 'RU-OMS'), ('56', 'RU-ORE'), ('57', 'RU-ORL'), ('58', 'RU-PNZ'), ('59', 'RU-PER'), ('60', 'RU-PSK'),
    ('61', 'RU-ROS'), ('62', 'RU-RYA'), ('63', 'RU-SAM'), ('64', 'RU-SAR'), ('65', 'RU-SAK'), ('66', 'RU-SVE'),
    ('67', 'RU-SMO'), ('68', 'RU-TAM'), ('69', 'RU-TVE'), ('70', 'RU-TOM'), ('71', 'RU-TUL'), ('72', 'RU-TYU'),
    ('73', 'RU-ULY'), ('74', 'RU-CHE'), ('75', 'RU-ZAB'), ('76', 'RU-YAR'), ('77', 'RU-MOW'), ('78', 'RU-SPE'),
    ('79', 'RU-YEV'), ('83', 'RU-NEN'), ('86', 'RU-KHM'), ('87', 'RU-CHU'), ('89', 'RU-YAN')
) AS g (code, geo)
WHERE r.code = g.code;

-- Сферы жизни, по которым считаются настроения. Модель относит запрос к одной из них по названию
-- и подсказке; список правится в кабинете.
CREATE TABLE search_spheres (
    id       smallint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name     text NOT NULL UNIQUE,
    hint     text NOT NULL DEFAULT '',
    position smallint NOT NULL DEFAULT 0
);

INSERT INTO search_spheres (name, hint, position) VALUES
    ('Цены', 'подорожание продуктов, товаров и услуг, цены на бензин, инфляция', 1),
    ('Работа и зарплаты', 'поиск работы, увольнения, сокращения, задержки и размер зарплат, МРОТ', 2),
    ('Пенсии и пособия', 'пенсии, пособия, выплаты, льготы, материнский капитал', 3),
    ('Жилье и ЖКХ', 'ипотека, аренда, тарифы ЖКХ, отопление, отключения воды, света и газа', 4),
    ('Кредиты и сбережения', 'кредиты, долги, банкротство, вклады, курс рубля, банки', 5),
    ('Налоги и штрафы', 'налоги, вычеты, штрафы, пошлины, сборы', 6),
    ('Здоровье', 'лекарства, больницы, запись к врачу, болезни, эпидемии', 7),
    ('Транспорт и дороги', 'проезд, общественный транспорт, дороги, автомобили', 8),
    ('Бизнес', 'ИП, самозанятые, маркетплейсы, проверки, условия для бизнеса', 9),
    ('Образование', 'школы, детские сады, вузы, экзамены', 10),
    ('Безопасность', 'чрезвычайные происшествия, атаки, непогода, угрозы для жителей', 11);

-- Слова-фильтры: запрос, где встречается такое слово или фраза целиком, – переход на сайт или в приложение,
-- а не настроение. Применяются при чтении, поэтому правка списка сразу меняет выдачу.
CREATE TABLE search_stoplist (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    phrase     text NOT NULL UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
);

INSERT INTO search_stoplist (phrase) VALUES
    ('google'), ('гугл'), ('яндекс'), ('yandex'), ('ютуб'), ('youtube'), ('rutube'), ('рутуб'),
    ('вк'), ('vk'), ('вконтакте'), ('одноклассники'), ('телеграм'), ('telegram'), ('ватсап'), ('whatsapp'),
    ('госуслуги'), ('авито'), ('вайлдберриз'), ('wildberries'), ('озон'), ('ozon'), ('дзен'),
    ('почта'), ('mail'), ('переводчик'), ('погода'), ('кинопоиск'), ('личный кабинет'), ('вход'), ('войти'),
    ('скачать'), ('смотреть онлайн'), ('порно');

-- Поисковый запрос: текст в одном виде (строчные буквы, ё как е, одиночные пробелы) и его разметка.
CREATE TABLE search_queries (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    text               text NOT NULL UNIQUE,
    first_seen_at      timestamptz NOT NULL DEFAULT now(),
    last_seen_at       timestamptz NOT NULL DEFAULT now(),
    -- новости, которыми источник объясняет всплеск: [{"title": ..., "url": ..., "source": ...}]
    context            jsonb NOT NULL DEFAULT '[]',
    -- вид запроса по модели: mood – заботы жителей, event – интерес к событию, entertainment – развлечения,
    -- спорт, знаменитости, navigation – переход на сайт, other – прочее; NULL – еще не размечен
    kind               text CHECK (kind IN ('mood', 'event', 'entertainment', 'navigation', 'other')),
    sphere_id          smallint REFERENCES search_spheres (id) ON DELETE SET NULL,
    -- тревожность: 0 – спокойный интерес, 1 – беспокойство, 2 – сильная тревога
    concern            smallint CHECK (concern BETWEEN 0 AND 2),
    -- что волнует людей, одной строкой
    summary            text,
    embedding          vector(1024),
    annotation_version integer NOT NULL DEFAULT 0,
    annotated_at       timestamptz,
    attempts           smallint NOT NULL DEFAULT 0,
    last_error         text,
    -- решение человека: show – это настроение, hide – мусор; сильнее разметки и слов-фильтров
    decision           text CHECK (decision IN ('show', 'hide')),
    decided_at         timestamptz
);

CREATE INDEX search_queries_last_seen_idx ON search_queries (last_seen_at);

-- Объем запроса: по источнику, региону (NULL – вся Россия) и периоду. Для Google Trends – день,
-- когда запрос взлетел, и примерное число поисков («2000+» – 2000).
CREATE TABLE search_query_stats (
    query_id     bigint NOT NULL REFERENCES search_queries (id) ON DELETE CASCADE,
    provider     text NOT NULL CHECK (provider IN ('google_trends', 'wordstat')),
    region_code  text REFERENCES regions (code),
    period       text NOT NULL DEFAULT 'day' CHECK (period IN ('day', 'week', 'month')),
    -- первый день периода по московскому времени
    day          date NOT NULL,
    traffic      bigint NOT NULL CHECK (traffic >= 0),
    -- когда запрос взлетел (Google Trends)
    started_at   timestamptz,
    collected_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE NULLS NOT DISTINCT (query_id, provider, region_code, period, day)
);

CREATE INDEX search_query_stats_day_idx ON search_query_stats (day, region_code);

-- migrate:down

DROP TABLE search_query_stats;
DROP TABLE search_queries;
DROP TABLE search_stoplist;
DROP TABLE search_spheres;
ALTER TABLE regions DROP COLUMN trends_geo;
