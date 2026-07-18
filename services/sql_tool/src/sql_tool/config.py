from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str
    readonly_database_url: str
    grpc_port: int = 50052
    upstream_timeout_seconds: float = 5.0
    log_level: str = "INFO"
