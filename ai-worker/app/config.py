from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    amqp_url: str
    queue: str = "news_indexing"

    # Без ключа воркер считает только векторы, выжимку и отрасли допишет, когда ключ появится
    gigachat_credentials: str = ""
    gigachat_scope: str = "GIGACHAT_API_PERS"
    gigachat_model: str = "GigaChat-2"
    # У ключа физлица один поток: запросы к GigaChat строго по одному
    gigachat_max_concurrency: int = 1
    gigachat_ca_bundle_file: str | None = None
    gigachat_timeout: float = 60.0

    # Выжимка через любую модель с API в формате OpenAI (на сервере шлюз GigaChat, локально Ollama).
    # gigachat (по умолчанию) или openai
    llm_provider: str = "gigachat"
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "qwen2.5:7b"
    llm_api_key: str = "ollama"
    llm_timeout: float = 120.0

    # Ограничитель обращений к модели на весь воркер (app/gate.py): шлюз GigaChat банит по IP за частые
    # запросы. Не чаще llm_rpm запросов в минуту (0 – без ограничения); после 429 – пауза не меньше
    # llm_pause_rate_sec; после отказа доступа (403) llm_denied_to_pause раз подряд – пауза llm_pause_denied_sec;
    # после llm_failures_to_pause сбоев подряд (5xx, таймауты) – пауза llm_pause_rate_sec.
    # llm_daily_limit – запросов в сутки (UTC), 0 – без лимита. Во время паузы статьи сохраняются с вектором,
    # без выжимки, и размечаются догонялкой позже
    llm_rpm: int = 6
    llm_daily_limit: int = 0
    llm_pause_rate_sec: int = 300
    llm_pause_denied_sec: int = 1800
    llm_denied_to_pause: int = 2
    llm_failures_to_pause: int = 5
    # бюджет шлюза исчерпан (дневной лимит расходов команды): пауза и проба раз в llm_pause_budget_sec
    llm_pause_budget_sec: int = 1800
    # Сверка выжимки со статьей – отдельный запрос к модели. Выключить – запросов почти вдвое меньше
    summary_check: bool = True

    # Эмбеддинги GigaChat (EmbeddingsGigaR, вектор 2560). Адрес и ключ по умолчанию – того же шлюза, что у модели
    # (LLM_BASE_URL, LLM_API_KEY); EMBEDDINGS_URL и EMBEDDINGS_API_KEY нужны, только если шлюз другой
    embeddings_url: str = ""
    embeddings_api_key: str = ""
    embeddings_model: str = "EmbeddingsGigaR"
    embeddings_dim: int = 2560

    # Темы статей: название, близкое к уже известной теме не меньше этого (косинусная близость векторов
    # названий), сводится к ней, иначе заводится новая тема. EmbeddingsGigaR на 400 темах: от 0,945 сводятся
    # верные пары («сирена» и «сирены», «налоги» и «налоги и сборы»), а разные регионы близки до 0,94
    # («тюменская область» и «омская область»), поэтому порог выше
    topic_similarity: float = 0.945
    # Статьи, размеченные старой версией вопросов модели, переразмечаются только за столько последних дней
    reannotate_days: int = 3
    # шкала важности (app/rescale.py): по статьям скольких последних дней и как часто пересчитывается
    scale_days: int = 7
    rescale_interval_sec: int = 900

    # Текст короче этого не обрабатывается: статус skipped
    min_text_length: int = 200
    # Попыток на временную ошибку (429, 5xx, таймаут), пауза растёт: 2, 4, 8 секунд
    max_attempts: int = 4
    retry_base_delay: float = 2.0

    # Догонялка: заново ставит в очередь застрявшие новости
    catchup_interval_sec: int = 600
    catchup_new_after_min: int = 15
    catchup_processing_after_min: int = 30
    catchup_batch: int = 500
    # сколько всего попыток у статьи со статусом failed, считая первую
    catchup_failed_attempts: int = 3

    stats_interval_sec: int = 60

    # Поисковые запросы жителей (#33, app/search.py): раз в столько секунд берутся неразмеченные запросы,
    # не больше search_batch за проход; модели они уходят пачками по search_batch_size
    search_interval_sec: int = 300
    search_batch: int = 40
    search_batch_size: int = 8
    # сколько раз пробовать запрос, на который модель не ответила
    search_max_attempts: int = 3
    # Домены верхнего уровня других стран: если все новости-пояснения запроса с таких сайтов, запрос – интерес
    # к событию за рубежом, а не забота жителей России, что бы ни ответила модель
    search_foreign_tlds: str = "ua"

    @property
    def embeddings_endpoint(self) -> str:
        return self.embeddings_url or self.llm_base_url.rstrip("/") + "/embeddings"

    @property
    def embeddings_key(self) -> str:
        return self.embeddings_api_key or self.llm_api_key

    @property
    def llm_enabled(self) -> bool:
        if self.llm_provider == "openai":
            return True
        return bool(self.gigachat_credentials.strip())
