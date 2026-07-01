from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "ElectionData Chatbot API"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    electiondata_api_base: str = "https://api.electiondata.my/v1"
    electiondata_api_key: str | None = None
    cors_origins: str = Field(default="http://localhost:4321,http://localhost:5173")
    http_timeout_seconds: float = 30.0
    max_tool_items: int = 12
    max_turns_per_session: int = 10

    @property
    def cors_origin_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
