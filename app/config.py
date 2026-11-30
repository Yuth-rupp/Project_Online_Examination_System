from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    environment: str = "development"
    database_url: str = "sqlite:///./examsystem.db"
    secret_key: str = "dev-examsystem-secret-change-in-production-2026"
    auto_seed_demo: bool = True
    brevo_api_key: str = ""
    brevo_sender_email: str = "no-reply@examsystem.edu"
    brevo_sender_name: str = "ExamSystem"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
