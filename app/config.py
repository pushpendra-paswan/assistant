from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    database_url: str
    openai_api_key: SecretStr  # hidden when printed or logged
    chat_model: str
    embedding_model: str
    user_id: str
    mcp_url: str

    @property
    def sqlalchemy_url(self) -> str:
        # The prefix tells SQLAlchemy to use psycopg 3.
        return self.database_url.replace("postgresql://", "postgresql+psycopg://", 1)


settings = Settings()
