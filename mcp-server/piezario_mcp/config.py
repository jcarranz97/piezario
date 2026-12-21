"""Settings, read from the environment."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Where the backend is and how to serve MCP."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    piezario_api_url: str = "http://piezario-backend:8000/api/v1"
    piezario_request_timeout: float = 30.0
    mcp_host: str = "0.0.0.0"  # noqa: S104 — a container listens on all interfaces
    mcp_port: int = 8002
    mcp_path: str = "/mcp"


settings = Settings()
