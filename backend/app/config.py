from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    jwt_secret: str

    embeddings_url: str = "http://localhost:8080/v1/embeddings"
    embeddings_model: str = "deepvk/USER-bge-m3"
    embeddings_dim: int = 1024
    jwt_expires_seconds: int = 7 * 24 * 3600

    # --- MCP: поиск новостей (search_economic_news) ---
    search_default_days: int = 30  # период по умолчанию, если ассистент не передал даты
    search_max_limit: int = 10  # больше статей за раз не отдаём
    search_candidates: int = 50  # сколько ближайших по вектору берём на пересортировку
    search_ef_search: int = 100  # точность HNSW-индекса (pgvector), должна быть не меньше candidates
    # веса итоговой оценки: близость к запросу, к задаче пользователя и свежесть
    search_weight_query: float = 0.6
    search_weight_task: float = 0.25
    search_weight_freshness: float = 0.15
    search_freshness_half_life_days: float = 7.0  # через столько дней свежесть падает вдвое
    search_timezone_offset_hours: int = 3  # границы дней и даты в ответе — по Москве
    article_max_chars: int = 30000  # get_news_article: длиннее — обрезаем, чтобы не забить контекст модели

    @property
    def async_database_url(self) -> str:
        return self.database_url.replace("postgresql://", "postgresql+asyncpg://", 1)

settings = Settings()