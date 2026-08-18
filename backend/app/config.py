from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="APP_", env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./assets.db"

    # Number of in-process workers draining the run queue.
    worker_count: int = 2

    # Probability that the product_image workflow raises an upstream error.
    # Overridden to 0.0 / 1.0 in tests so failure handling is deterministic.
    image_workflow_failure_rate: float = 0.35

    # Mocked workflows sleep to imitate latency; tests shrink this to keep the
    # suite fast without changing any production code path.
    workflow_speed_factor: float = 1.0

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
