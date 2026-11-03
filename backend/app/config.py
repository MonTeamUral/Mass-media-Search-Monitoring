from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    jwt_secret: str

    embeddings_url: str = "http://localhost:8080/v1/embeddings"
    embeddings_model: str = "deepvk/USER-bge-m3"
    embeddings_dim: int = 1024
    jwt_expires_seconds: int = 7 * 24 * 3600

    # ТЕСТОВАЯ ВЕРСИЯ: модель для чата в кабинете, любая с API в формате OpenAI (сейчас локальная Ollama)
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "qwen2.5:7b"
    llm_api_key: str = "ollama"
    # ТЕСТОВАЯ ВЕРСИЯ: поиск в интернете для чата (SearXNG). Пусто: ассистент отвечает только по статьям
    search_url: str = ""
    # ТЕСТОВАЯ ВЕРСИЯ: сохраненные страницы статей в Garage (S3), ключ только на чтение.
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