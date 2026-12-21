"""Application settings, read from the environment."""

from pydantic_settings import BaseSettings, SettingsConfigDict

# Placeholders that must never reach a non-debug deployment (NFR-013).
INSECURE_SECRET_KEY = "insecure-dev-secret-change-me"  # noqa: S105
INSECURE_ADMIN_PASSWORD = "piezario-admin"  # noqa: S105


class Settings(BaseSettings):
    """Every tunable the backend reads. One module-level instance below."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    APP_NAME: str = "Piezario API"
    VERSION: str = "0.1.0"
    # Set at image build time from the git commit; shown by /version.
    GIT_SHA: str = "dev"
    DEBUG: bool = False

    DATABASE_URL: str = "postgresql+psycopg://piezario:piezario@localhost:5433/piezario"

    SECRET_KEY: str = INSECURE_SECRET_KEY

    DEFAULT_ADMIN_USERNAME: str = "admin"
    DEFAULT_ADMIN_EMAIL: str = "admin@piezario.local"
    DEFAULT_ADMIN_PASSWORD: str = INSECURE_ADMIN_PASSWORD


settings = Settings()
