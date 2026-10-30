from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    jwt_secret: str

    embeddings_url: str = "http://localhost:8080/v1/embeddings"
    embeddings_model: str = "deepvk/USER-bge-m3"
    embeddings_dim: int = 1024
    jwt_expires_seconds: int = 7 * 24 * 3600

    @property
    def async_database_url(self) -> str:
        return self.database_url.replace("postgresql://", "postgresql+asyncpg://", 1)

settings = Settings()