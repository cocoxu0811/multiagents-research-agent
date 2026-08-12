from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    app_name: str = "DataAnalyst Multi-Agent"
    debug: bool = True

    minimax_api_key: str = ""
    minimax_base_url: str = "https://api.minimaxi.com/v1"
    minimax_model: str = "MiniMax-M2.7"

    upload_dir: str = "uploads"
    max_upload_size_mb: int = 100

    redis_url: str = "redis://localhost:6379"
    use_redis: bool = False

    max_sql_retries: int = 3

    # Research loop budgets (hard boundaries)
    max_research_steps: int = 12
    max_step_retries: int = 2
    max_replans: int = 2
    sql_timeout_seconds: int = 30
    sql_max_rows: int = 500

    # Isolated Python worker and persistent research artifacts
    sandbox_url: str = "http://127.0.0.1:8080"
    sandbox_token: str = "local-dev-sandbox-token"
    sandbox_timeout_seconds: int = 45
    sandbox_memory_mb: int = 768
    artifact_dir: str = "../artifacts"
    artifact_max_session_mb: int = 200
    artifact_retention_hours: int = 24

    cache_ttl_seconds: int = 3600
    cache_max_entries: int = 200

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
