from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    jwt_secret: str

    # Эмбеддинги GigaChat (EmbeddingsGigaR, вектор 2560). Адрес и ключ по умолчанию – того же шлюза, что у модели
    # (LLM_BASE_URL, LLM_API_KEY); EMBEDDINGS_URL и EMBEDDINGS_API_KEY нужны, только если шлюз другой
    embeddings_url: str = ""
    embeddings_api_key: str = ""
    embeddings_model: str = "EmbeddingsGigaR"
    embeddings_dim: int = 2560
    jwt_expires_seconds: int = 7 * 24 * 3600

    # --- MCP: поиск новостей (search_news) ---
    search_default_days: int = 30  # период по умолчанию, если ассистент не передал даты
    search_max_limit: int = 10  # больше статей за раз не отдаём
    search_candidates: int = 50  # сколько ближайших по вектору берём на пересортировку
    search_ef_search: int = 100  # точность HNSW-индекса (pgvector), должна быть не меньше candidates
    # Учитывать фокус пользователя на сервере: только новости его отрасли, выше – близкие к его задаче.
    # Выключено: поиск по всем новостям, фокус приходит в ответе, и отбирает по нему сам ИИ-ассистент
    search_use_focus: bool = False
    # веса итоговой оценки: близость к запросу, к задаче пользователя и свежесть
    search_weight_query: float = 0.6
    search_weight_task: float = 0.25
    search_weight_freshness: float = 0.15
    search_freshness_half_life_days: float = 7.0  # через столько дней свежесть падает вдвое
    search_timezone_offset_hours: int = 3  # границы дней и даты в ответе — по Москве
    article_max_chars: int = 30000  # get_news_article: длиннее — обрезаем, чтобы не забить контекст модели

    # похожие статьи у поискового запроса (#33): близость вектора статьи к вектору запроса с пояснением не меньше.
    # EmbeddingsGigaR, 25 запросов: верные статьи от 0,8, ложные («реал мадрид париж» – статья о Кейне) до 0,78,
    # случайные пары около 0,57
    query_news_similarity: float = 0.79

    # Журнал действий пользователей (app/services/events.py) и аналитика администратора: почты администраторов
    # через запятую – им открыт раздел «Аналитика»; события старше events_keep_days дней удаляются
    admin_emails: str = ""
    events_enabled: bool = True
    events_keep_days: int = 365

    # Регистрация по коду приглашения: если код задан, без него зарегистрироваться нельзя. Пусто – регистрация
    # открыта (локальная разработка). На сервере, открытом в интернет, задать обязательно
    registration_code: str = ""
    # Вопросов ассистенту на пользователя в час: модель дорогая, а кабинет может быть открыт в интернет; 0 – без лимита
    assistant_per_hour: int = 30

    # Telegram-бот (#31): его адрес без @ для ссылки «Подключить» в кабинете. Пусто – бот не настроен
    telegram_bot_username: str = ""

    # регион для приоритета «для меня», пока пользователь не вошел или не выбрал свой (66 – Свердловская область)
    default_region: str = "66"

    # --- чат ассистента в кабинете: любая модель с API в формате OpenAI ---
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "qwen2.5:7b"
    llm_api_key: str = "ollama"
    # аналитическая сводка (app/services/digest.py) той же моделью: сколько ждать ответа и сколько хранить сводку
    digest_timeout: float = 180.0
    digest_cache_seconds: int = 1800
    # поиск в интернете для чата (SearXNG). Пусто: ассистент отвечает только по статьям
    web_search_url: str = ""

    # --- сохраненные страницы статей в Garage (S3), ключ только на чтение ---
    # Пусто: ссылка «Сохраненный оригинал» отвечает, что хранилище не подключено
    s3_endpoint: str = ""
    s3_region: str = "garage"
    s3_bucket: str = "raw-pages"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""

    @property
    def async_database_url(self) -> str:
        return self.database_url.replace("postgresql://", "postgresql+asyncpg://", 1)

settings = Settings()
