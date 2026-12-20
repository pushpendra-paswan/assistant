from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    database_url: str
    openai_api_key: SecretStr  # hidden when printed or logged
    chat_model: str
    embedding_model: str
    mcp_url: str
    jwt_secret_key: SecretStr  # signs the tokens, hidden like the OpenAI key
    jwt_expire_minutes: int
    mcp_api_key: SecretStr  # the app sends it, the MCP server checks it
    redis_url: str  # only for the rate limit counters
    cohere_api_key: SecretStr  # for the reranker, hidden like the other keys
    rerank_model: str

    @property
    def sqlalchemy_url(self) -> str:
        # The prefix tells SQLAlchemy to use psycopg 3.
        return self.database_url.replace("postgresql://", "postgresql+psycopg://", 1)


settings = Settings()
