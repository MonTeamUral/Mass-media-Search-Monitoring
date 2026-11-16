"""Pydantic-схемы запросов и ответов.

Имена классов совпадают с components/schemas в contracts/openapi.yaml: FastAPI берёт имя класса
как имя схемы в /api/openapi.json, а фронт генерирует типы по этим именам.
ORM-модели с такими же именами (Industry, User, ApiToken) импортируются в роутерах как models.X.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from pydantic.json_schema import SkipJsonSchema

# --- auth ---


class Credentials(BaseModel):
    # maxLength из контракта только для документации: длину почты (до 254) проверяет сам EmailStr
    email: EmailStr = Field(json_schema_extra={"maxLength": 254})
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def strip_email(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("email")
    @classmethod
    def lower_email(cls, value: str) -> str:
        return value.lower()


class Registration(Credentials):
    invite_code: str | None = Field(
        None, max_length=100, description="Код приглашения: нужен, если регистрация по приглашению"
    )


class RegistrationInfo(BaseModel):
    invite_required: bool = Field(description="Регистрация только по коду приглашения от администратора")


class User(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    created_at: datetime
    is_admin: bool = Field(False, description="Администратор: ему открыт раздел «Аналитика» (ADMIN_EMAILS)")


class AuthResponse(BaseModel):
    # поле со значением по умолчанию в ответе всё равно есть всегда — в схеме отмечаем его обязательным
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    access_token: str = Field(description="JWT для заголовка Authorization")
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Через сколько секунд токен истечёт", examples=[604800])
    user: User


# --- focus ---


class Industry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str = Field(examples=["energy"])
    name: str = Field(examples=["Энергетика"])


class Focus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # обязательные поля, которые могут быть null: без значения по умолчанию
    industry_code: str | None = Field(examples=["energy"])
    task_text: str = Field(examples=["Анализ рисков Газпрома по поставкам газа в Европу"])
    region_code: str | None = Field(
        description="Мой регион, код из /api/regions: статьи о нем важнее для меня. "
        "null – регион по умолчанию (Свердловская область)",
        examples=["66"],
    )
    updated_at: datetime | None


class FocusUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    industry_code: str | None = Field(description="Код из /api/industries или null, чтобы снять отрасль")
    task_text: str = Field(max_length=2000)
    region_code: str | None = Field(None, description="Код из /api/regions или null – регион по умолчанию")


# --- tokens ---


class TokenCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)


class ApiToken(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str = Field(examples=["Рабочий ноутбук"])
    created_at: datetime
    last_used_at: datetime | None = Field(
        description="Когда ассистент последний раз подключался с этим ключом; null — ещё ни разу"
    )


class ApiTokenCreated(ApiToken):
    token: str = Field(
        description="Ключ целиком. Показывается один раз, потом его не получить.",
        examples=["msmm_3f9c2a7e5b1d4c8f9a0b6e2d7c1f4a3b"],
    )


# --- system ---


class Health(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    status: Literal["ok"] = "ok"


class TelegramBot(BaseModel):
    username: str | None = Field(
        description="Адрес бота без @ для ссылки t.me/<адрес>?start=<ключ доступа>; null – бот не настроен",
        examples=["msmm_news_bot"],
    )


class NewsByStatus(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    new: int = Field(0, description="Ждут обработки")
    processing: int = 0
    indexed: int = Field(0, description="Готовы к поиску")
    skipped: int = Field(0, description="Пустые или слишком короткие")
    failed: int = Field(0, description="Не удалось обработать")


class Stats(BaseModel):
    news_total: int = Field(description="Всего новостей в базе")
    news_by_status: NewsByStatus
    sources_enabled: int = Field(description="Сколько источников включено")
    last_collected_at: datetime | None = Field(description="Когда collector последний раз нашёл новость")
    last_indexed_at: datetime | None = Field(description="Когда ai-worker последний раз обработал новость")


# --- news ---

Priority = Literal["high", "medium", "low"]
SourceTrust = Literal["official", "media", "other"]
SummaryCheck = Literal["ok", "issues"]
Abroad = Literal["no", "affects_russia", "only"]


class Region(BaseModel):
    code: str = Field(description="Двузначный код субъекта РФ", examples=["66"])
    name: str = Field(examples=["Свердловская область"])
    federal_district: str = Field(examples=["Уральский"])


class RegionRef(BaseModel):
    code: str = Field(examples=["66"])
    name: str = Field(examples=["Свердловская область"])


class TopicRef(BaseModel):
    id: int
    name: str = Field(examples=["цены на топливо"])


class TopicCount(TopicRef):
    count: int = Field(description="Статей с этой темой за период")


class NewsItem(BaseModel):
    id: int
    title: str
    url: str
    source_id: int
    source: str = Field(description="Название источника", examples=["РБК"])
    source_trust: SourceTrust = Field(description="Надежность источника: official – госорган или Банк России")
    published_at: datetime
    collected_at: datetime
    status: Literal["new", "processing", "indexed", "skipped", "failed"]
    summary: str | None = Field(description="Выжимка от модели; null – еще не готова или модель отказалась")
    industry_codes: list[str] = Field(examples=[["finance", "macro"]])
    excerpt: str = Field(description="Начало текста статьи")
    priority: Priority | None = Field(description="Полоса общего балла: high от 7, medium от 4; null – не посчитан")
    priority_score: int | None = Field(description="Важность 1–10 для страны, одна для всех; null – не посчитана")
    priority_score_local: int | None = Field(
        description="Важность 1–10 для регионов статьи: по ней идет «Главное в регионе»; null – не посчитана"
    )
    coverage: int = Field(default=1, description="Резонанс: сколько разных изданий написали о том же событии, "
                          "вместе с изданием статьи")
    priority_estimated: bool = Field(
        default=False, description="Модель статью не разметила (война и политика): важность по похожим статьям"
    )
    priority_decision: str | None = Field(
        default=None, description="Решение властей, которое модель нашла в статье, ее словами; null – решения нет"
    )
    my_priority_score: int | None = Field(
        description="Для вас 1–10: близость к моей задаче, мой регион и моя сфера с поправкой на важность. "
        "Без задачи и сферы – важность с учетом моего региона; null – статья еще не обработана"
    )
    my_task_match: float | None = Field(
        default=None, description="Близость к моей задаче по моей шкале, 0..1: от 0,6 статья идет в «По вашей "
        "задаче»; null – задачи нет"
    )
    my_region: bool = Field(default=False, description="Статья о моем регионе (у статьи не больше трех регионов)")
    my_sphere: bool = Field(default=False, description="Статья из моей сферы")
    priority_reasons: list[str] = Field(description="Почему новость важна или нет, по фактам статьи")
    priority_factors: list[str] = Field(
        description="Из чего сложился приоритет: authority_*, reach_*, impact_*, figures, official, abroad_*, trivia"
    )
    regions: list[str] = Field(description="Коды регионов, которых касается статья", examples=[["66", "74"]])
    abroad: Abroad | None = Field(
        description="no – в России, affects_russia – за рубежом, но влияет на Россию, only – только за рубежом"
    )
    topics: list[TopicRef] = Field(description="Темы статьи, их выделяет система")
    summary_check: SummaryCheck | None = Field(description="Сверка выжимки со статьей; null – не проверялась")
    summary_issues: list[str] = Field(description="Расхождения выжимки со статьей, если они нашлись")
    image_url: str | None = Field(
        description="Картинка статьи на сайте источника: кабинет загружает ее по ссылке; null – картинки нет"
    )


class MapItem(BaseModel):
    id: int
    title: str
    source: str = Field(examples=["E1.RU"])
    published_at: datetime
    regions: list[str] = Field(description="Коды регионов статьи: точка ставится в каждом", examples=[["66"]])
    priority_score: int | None = Field(description="Важность 1–10 для страны")
    my_priority_score: int | None = Field(description="Для вас 1–10: число и цвет точки при score=mine")


class NewsMap(BaseModel):
    items: list[MapItem] = Field(description="Статьи периода с регионами, сначала больший приоритет (параметр score)")
    with_regions: int = Field(description="Сколько всего статей периода с регионами: на карту попадают первые limit")
    without_region: int = Field(description="Сколько статей периода без региона: федеральные и о загранице")


class DigestPoint(BaseModel):
    text: str = Field(description="Вывод: одно-два предложения")
    refs: list[int] = Field(description="Номера статей из articles, на которых основан вывод")


class DigestArticle(BaseModel):
    n: int = Field(description="Номер статьи, на него ссылаются выводы")
    id: int
    title: str
    source: str
    url: str
    published_at: datetime
    priority_score: int | None
    my_priority_score: int | None


class NewsDigest(BaseModel):
    generated_at: datetime = Field(description="Когда составлена сводка: она хранится в кэше до получаса")
    region: RegionRef | None = Field(description="Мой регион, для которого написан раздел region")
    task: str | None = Field(description="Моя текущая задача, для которой написан раздел task_points; null – не задана")
    available: bool = Field(description="Модель составила выводы; false – не ответила, есть только статьи")
    note: str | None = Field(
        None, description="Почему выводов нет, если причина известна: например, исчерпан дневной лимит ИИ"
    )
    articles: list[DigestArticle] = Field(description="Статьи, по которым написана сводка")
    main: list[DigestPoint] = Field(description="Главные выводы периода, самые важные первыми")
    task_points: list[DigestPoint] = Field(description="Что в статьях периода важно для моей текущей задачи")
    region_points: list[DigestPoint] = Field(description="Что важно для моего региона")
    trends: list[DigestPoint] = Field(description="Тенденции: что стоит за растущими темами")
    watch: list[DigestPoint] = Field(description="На что обратить внимание в ближайшее время")


class NewsPage(BaseModel):
    items: list[NewsItem]
    total: int = Field(description="Сколько всего новостей подходит под отбор")


class NewsTrend(BaseModel):
    id: int = Field(description="Тема из /api/topics")
    name: str = Field(examples=["цены на топливо"])
    now: int = Field(description="Статей за последние 7 дней")
    before: int = Field(description="Статей за 7 дней до того")
    change: int | None = Field(
        description="На сколько процентов выросла доля статей темы против прошлой недели; null – неделей ранее "
        "статей по теме не было или недели нельзя сравнить (trends_comparable)"
    )


class NewsDay(BaseModel):
    date: date
    total: int
    high: int = Field(description="Из них важных для меня: «для вас» от 7")


class NewsOverview(BaseModel):
    total: int = Field(description="Статей за период")
    high: int = Field(description="Из них важных для меня: «для вас» от 7")
    important: int = Field(description="Из них важных событий: важность для страны от 7")
    region: RegionRef | None = Field(description="Мой регион: статьи о нем идут в «Главное в регионе»")
    task: str | None = Field(description="Моя текущая задача из личного кабинета; null – не задана или вход не выполнен")
    task_events: list[NewsItem] = Field(description="Статьи периода по моей задаче (my_task_match от 0,6), о моем "
                                        "регионе или всероссийские – без местных новостей других регионов; "
                                        "сначала больший балл «для вас»")
    key_events: list[NewsItem] = Field(description="По баллу «для вас», при равенстве новые выше")
    region_events: list[NewsItem] = Field(description="Главное в моем регионе: по важности для региона")
    country_events: list[NewsItem] = Field(description="Главное по стране: по общему приоритету, без зарубежья")
    trends: list[NewsTrend] = Field(
        description="Тенденции недели: темы, доля статей о которых выросла против прошлой недели. Если недели "
        "нельзя сравнить – самые частые темы недели"
    )
    trends_comparable: bool = Field(
        description="Можно ли сравнить с прошлой неделей: неделей ранее собрано не меньше половины статей этой недели"
    )
    days: list[NewsDay] = Field(description="Последние прошлые дни со статьями, новые сверху: для архива сводок")


class SimilarNews(BaseModel):
    id: int
    title: str
    source: str
    published_at: datetime
    similarity: float = Field(description="Близость по смыслу к статье, 0..1")


class NewsDetail(NewsItem):
    content: str = Field(description="Полный текст статьи, абзацы разделены пустой строкой")
    content_html: str | None = Field(
        description="Тело статьи с разметкой источника: абзацы, заголовки, списки, ссылки, цитаты, таблицы, "
        "картинки и видео. Очищено collector, перед показом чистится еще раз. null – есть только content"
    )
    has_original: bool = Field(description="Collector сохранил исходную страницу: ее отдает /api/news/{id}/original")
    similar: list[SimilarNews] = Field(description="Похожие по смыслу статьи, без копий с тем же заголовком")


class NewsSearchResult(NewsItem):
    similarity: float = Field(description="Близость по смыслу к запросу, 0..1")


class SourceItem(BaseModel):
    id: int
    name: str
    kind: Literal["rss", "html", "telegram"]
    url: str
    enabled: bool = Field(description="Collector опрашивает источник: общий выключатель администратора")
    state: Literal["ok", "late", "waiting", "disabled"] = Field(
        description="Как идет сбор: ok – опрошен вовремя, late – давно не опрашивался, waiting – еще ни разу, "
        "disabled – отключен администратором"
    )
    hidden: bool = Field(description="Пользователь скрыл источник у себя; без входа всегда false")
    trust: SourceTrust
    region: RegionRef | None = Field(description="Регион источника; null – всероссийский")
    last_polled_at: datetime | None
    news_total: int
    news_24h: int = Field(description="Собрано за последние 24 часа")
    summary_issues: int = Field(description="Сколько выжимок сверка нашла расходящимися со статьей")
    high_priority: int = Field(description="Сколько новостей с общим приоритетом от 7")


# --- поисковые запросы жителей (#33) ---

QueryKind = Literal["mood", "event", "entertainment", "navigation", "other"]
QueryHiddenReason = Literal["decision", "stoplist", "pending", "event", "entertainment", "navigation", "other"]


class SearchSphere(BaseModel):
    id: int
    name: str = Field(examples=["Цены"])
    hint: str = Field(description="О чем сфера: подсказка модели", examples=["подорожание продуктов, товаров и услуг"])


class SphereRef(BaseModel):
    id: int
    name: str


class QueryNews(BaseModel):
    title: str
    url: str
    source: str = Field(description="Сайт новости, как его называет поисковик")


class SphereMood(BaseModel):
    id: int | None = Field(description="Сфера; null – настроения без сферы («Другое»)")
    name: str
    queries: int = Field(description="Сколько запросов-настроений за период")
    traffic: int = Field(description="Примерное число поисков за период")
    prev_queries: int = Field(description="То же за прошлый период такой же длины")
    prev_traffic: int
    worried: int = Field(description="Сколько из запросов тревожные: беспокойство или сильная тревога")
    top: list[str] = Field(description="Самые частые запросы сферы за период, до 3")


class MoodTotals(BaseModel):
    queries: int
    traffic: int
    prev_queries: int
    prev_traffic: int


class QueryMoods(BaseModel):
    region: RegionRef | None = Field(description="Регион; null – вся Россия")
    available: bool = Field(description="По региону есть данные поисковика: у части регионов их нет")
    date_from: date
    date_to: date
    prev_from: date = Field(description="Прошлый период для сравнения: начало")
    prev_to: date
    spheres: list[SphereMood] = Field(description="Все сферы, сначала с большим числом поисков")
    total: MoodTotals
    hidden: int = Field(description="Сколько запросов периода скрыто как мусор")
    pending: int = Field(description="Сколько запросов периода еще не разобрано")
    updated_at: datetime | None = Field(description="Когда последний раз собирались запросы региона")


class SearchQueryItem(BaseModel):
    id: int
    text: str = Field(examples=["ипотека"])
    kind: QueryKind | None = Field(
        description="Что стоит за запросом: mood – заботы жителей, event – интерес к событию, entertainment – "
        "развлечения и спорт, navigation – переход на сайт, other – прочее; null – еще не разобран"
    )
    sphere: SphereRef | None
    concern: int | None = Field(description="Тревожность: 0 – спокойно, 1 – беспокойство, 2 – сильная тревога")
    summary: str | None = Field(description="Что ищут люди и почему, одной фразой")
    traffic: int = Field(description="Примерное число поисков за период")
    days: int = Field(description="Сколько дней периода запрос был в числе взлетевших")
    first_day: date
    last_day: date
    started_at: datetime | None = Field(description="Когда запрос взлетел")
    news: list[QueryNews] = Field(description="Новости, которыми поисковик объясняет всплеск")
    decision: Literal["show", "hide"] | None = Field(description="Решение человека: показать или скрыть")
    visible: bool = Field(description="Запрос показан как настроение жителей")
    hidden_reason: QueryHiddenReason | None = Field(
        description="Почему скрыт: decision – вручную, stoplist – слово-фильтр, pending – еще не разобран, "
        "иначе вид запроса"
    )
    stop_phrase: str | None = Field(description="Слово-фильтр, из-за которого запрос скрыт")


class SearchQueryPage(BaseModel):
    total: int
    items: list[SearchQueryItem]


class QueryDay(BaseModel):
    day: date
    traffic: int


class RelatedNews(BaseModel):
    id: int
    title: str
    source: str
    published_at: datetime
    similarity: float = Field(description="Близость по смыслу к запросу, 0..1")


class SearchQueryDetail(SearchQueryItem):
    series: list[QueryDay] = Field(description="Число поисков по дням, все собранные дни")
    related: list[RelatedNews] = Field(description="Похожие по смыслу статьи из собранных")


class QueryDecision(BaseModel):
    decision: Literal["show", "hide"] | None = Field(
        description="show – это настроение жителей, hide – мусор, null – вернуть решение модели"
    )


class StopPhrase(BaseModel):
    id: int
    phrase: str = Field(examples=["госуслуги"])


class StopPhraseCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    phrase: str = Field(min_length=2, max_length=60, description="Слово или фраза: запросы с ними скрываются")


# --- журнал действий и аналитика администратора ---


class TrackEvent(BaseModel):
    kind: Literal["page", "action"] = Field(description="page – открыта страница, action – действие в кабинете")
    name: str = Field(min_length=1, max_length=100, examples=["/events", "pdf_download"])
    details: dict = Field(default_factory=dict, description="Подробности: до 30 полей, длинный текст обрезается")


class AdminTotals(BaseModel):
    users_total: int = Field(description="Всего зарегистрировано")
    users_new: int = Field(description="Зарегистрировались за период")
    active_users: int = Field(description="Пользователей с действиями за период")
    visitors: int = Field(description="Посетителей кабинета, включая без входа")
    page_views: int
    questions: int = Field(description="Вопросов ИИ-ассистенту")
    searches: int = Field(description="Поисков по словам и по смыслу")
    downloads: int = Field(description="Скачанных PDF-сводок")
    bot_users: int = Field(description="Пользователей Telegram-бота")
    mcp_calls: int = Field(description="Вызовов инструментов ИИ-ассистентами по MCP")
    errors: int = Field(description="Ответов с ошибкой сервера (5xx)")


class AdminDay(BaseModel):
    date: date
    active_users: int
    visitors: int
    page_views: int
    questions: int
    requests: int


class CountItem(BaseModel):
    name: str
    count: int
    users: int = Field(description="Сколько разных пользователей")


class AdminQuestion(BaseModel):
    id: int = Field(description="Запись журнала: по ней вопрос можно удалить")
    created_at: datetime
    user_id: int | None
    email: str | None
    client: str
    question: str


class AdminOverview(BaseModel):
    date_from: date
    date_to: date
    totals: AdminTotals
    days: list[AdminDay]
    clients: list[CountItem] = Field(description="web – кабинет, bot – Telegram, mcp – ИИ-ассистенты, api – прочие")
    pages: list[CountItem]
    actions: list[CountItem]
    searches: list[CountItem] = Field(description="Частые слова поиска")
    requests: list[CountItem] = Field(description="Частые запросы к API")
    errors: list[CountItem] = Field(description="Запросы с ошибками (4xx и 5xx), name – «код адрес»")
    questions: list[AdminQuestion] = Field(description="Последние вопросы ассистенту")


class AdminUser(BaseModel):
    id: int
    email: str
    created_at: datetime
    region: RegionRef | None
    last_seen: datetime | None
    events: int
    page_views: int
    questions: int
    searches: int
    clients: list[str]


class AdminEvent(BaseModel):
    id: int
    created_at: datetime
    user_id: int | None
    email: str | None
    client: str
    visitor: str | None
    kind: Literal["request", "page", "action", "tool"]
    name: str
    status: int | None
    duration_ms: int | None
    details: dict
    ip: str | None


class AdminEventPage(BaseModel):
    total: int
    items: list[AdminEvent]


class AdminDeleted(BaseModel):
    deleted: int = Field(description="Сколько записей журнала удалено")


# --- assistant ---


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, description="Разговор целиком, последнее – новый вопрос")
    article_id: int | None = Field(None, description="Разговор об одной статье: модель получает ее полный текст")
    article_ids: list[int] = Field(
        [], max_length=3,
        description="Статьи, отмеченные в вопросе (до 3): модель получает их тексты. Если заданы, article_id не нужен",
    )

    @field_validator("messages")
    @classmethod
    def ends_with_question(cls, value: list[ChatMessage]) -> list[ChatMessage]:
        if value[-1].role != "user":
            raise ValueError("последнее сообщение должно быть вопросом пользователя")
        return value


# --- ошибки (только для документации: ответ собирает app/errors.py) ---

ErrorCode = Literal[
    "validation_error", "email_taken", "invalid_credentials", "unauthorized", "not_found", "unknown_industry",
    "embedder_unavailable", "storage_unavailable", "invite_required", "too_many_requests", "forbidden",
    "model_limit",
]


class ErrorBody(BaseModel):
    code: ErrorCode
    message: str = Field(
        description="Текст для человека, на русском",
        examples=["Неверная почта или пароль. Проверьте раскладку и попробуйте ещё раз."],
    )
    # необязательная строка: в схеме без null, в ответе поле просто отсутствует
    field: str | SkipJsonSchema[None] = Field(None, description="Поле запроса, к которому относится ошибка")


class Error(BaseModel):
    error: ErrorBody
