"""Application settings, read from the environment."""

from pydantic_settings import BaseSettings, SettingsConfigDict

# Placeholders that must never reach a non-debug deployment (NFR-013).
INSECURE_SECRET_KEY = "insecure-development-secret-change-me-please"  # noqa: S105
INSECURE_ADMIN_PASSWORD = "piezario-admin"  # noqa: S105
INSECURE_SOURCE_TOKEN_KEY = "insecure-source-token-key-change-me"  # noqa: S105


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
    JWT_ALGORITHM: str = "HS256"
    # FR-004: a session lasts seven days.
    JWT_EXPIRE_MINUTES: int = 60 * 24 * 7
    # NFR-012: login attempts per client IP per minute.
    LOGIN_RATE_LIMIT_PER_MINUTE: int = 10

    # The file store (STORAGE_BACKEND=local): content-addressed blobs.
    MEDIA_ROOT: str = "./data/files"
    # Where clones are checked out while a sync runs; removed afterwards.
    WORK_DIR: str = "/tmp"  # noqa: S108
    # Encrypts the GitHub read tokens at rest (FR-205). Any string; a key
    # is derived from it. Rotating it makes every stored token unreadable.
    SOURCE_TOKEN_KEY: str = INSECURE_SOURCE_TOKEN_KEY
    # The customizer (FR-271 to FR-281). `process` runs generators as a
    # plain subprocess of the worker, under the worker's own Python: for
    # tests and docker compose only, with no isolation. `kubernetes` runs
    # each as a Job (NFR-011). `off` hides the customizer.
    CUSTOMIZER_RUNNER: str = "process"
    # Runtime name -> image, for the kubernetes runner (FR-275).
    CUSTOMIZER_RUNTIMES: dict[str, str] = {}
    CUSTOMIZER_DEFAULT_RUNTIME: str = "cad-py312"
    CUSTOMIZER_TIMEOUT_SECONDS: int = 300
    # What one run may write, in all (NFR-011).
    CUSTOMIZER_MAX_OUTPUT_BYTES: int = 200 * 1024**2
    # Generated files go 30 days after their last download (FR-279).
    CUSTOMIZER_EXPIRE_DAYS: int = 30
    CUSTOMIZER_MEMORY: str = "2Gi"
    CUSTOMIZER_CPU: str = "1"
    # The Jobs run in the worker's namespace and mount the file store's
    # claim, the only volume that holds the run directories.
    CUSTOMIZER_NAMESPACE: str = ""
    CUSTOMIZER_FILES_CLAIM: str = "piezario-files"
    # MEDIA_ROOT's path inside that claim's volume ("" when it is the root).
    CUSTOMIZER_FILES_SUBPATH: str = ""

    # Slicing (FR-300 to FR-303, FR-318). Slices run through the
    # customizer's runner, from this runtime's image, with the active
    # slicer version mounted read-only. A slice is heavier than most
    # generations: more memory, more time.
    SLICER_RUNTIME: str = "slicer-base"
    SLICER_TIMEOUT_SECONDS: int = 900
    SLICER_MEMORY: str = "4Gi"
    SLICER_CPU: str = "2"
    SLICER_EXPIRE_DAYS: int = 30
    # Where the printer bridge looks for printers, as CIDR blocks. Empty:
    # printers are added by their address only.
    PRINTER_SUBNETS: list[str] = []

    # NFR-010: a clone is shallow, and capped in bytes and in time.
    GIT_CLONE_MAX_BYTES: int = 2 * 1024**3
    GIT_CLONE_TIMEOUT_SECONDS: int = 600
    # A sync still "running" after this long died with its worker.
    SYNC_STALE_AFTER_SECONDS: int = 3600
    WORKER_POLL_SECONDS: float = 2.0
    # How often the worker looks for scheduled syncs that are due.
    SCHEDULER_TICK_SECONDS: int = 60

    # Uploads (FR-054, FR-060). A file is sent in chunks so a dropped
    # connection resumes rather than restarts.
    MAX_UPLOAD_FILE_BYTES: int = 512 * 1024**2
    # Fonts and icons added on the server (FR-296).
    MAX_FONT_BYTES: int = 20 * 1024**2
    MAX_ICON_FILE_BYTES: int = 2 * 1024**2
    # A supply photo (FR-123); the browser downscales first, this is the cap.
    MAX_SUPPLY_PHOTO_BYTES: int = 2 * 1024**2
    # svgapi.com's public demo key: shared and throttled. Set your own.
    SVGAPI_KEY: str = "Ty5WcDa63E"
    MAX_UPLOAD_CHUNK_BYTES: int = 32 * 1024**2
    # NFR-009: an archive is capped on the wire, unpacked, and in entries;
    # an entry that expands more than this ratio is treated as a bomb.
    MAX_ARCHIVE_BYTES: int = 1024**3
    MAX_ARCHIVE_UNPACKED_BYTES: int = 2 * 1024**3
    MAX_ARCHIVE_ENTRIES: int = 2000
    MAX_ARCHIVE_RATIO: int = 100
    # Extensions accepted on upload, beyond every kind the importer knows
    # (app/imports/kinds.py). Empty means exactly those plus .zip.
    UPLOAD_EXTRA_EXTENSIONS: list[str] = []
    # An upload nobody finished is dropped after this long.
    UPLOAD_ABANDONED_AFTER_SECONDS: int = 24 * 3600

    # Downloads (FR-168, FR-169). A link is signed, bound to one file or
    # one project archive, and expires.
    DOWNLOAD_LINK_TTL_SECONDS: int = 300
    # Where a browser reaches this API, e.g. http://api.piezario.lan/api/v1.
    # Set, a download link points straight here and the bytes skip the
    # frontend; empty, links are relative and the frontend relays them.
    PUBLIC_API_URL: str = ""
    # FR-175: a project archive is refused, not truncated, past these.
    MAX_ARCHIVE_DOWNLOAD_BYTES: int = 4 * 1024**3
    MAX_ARCHIVE_DOWNLOAD_FILES: int = 2000

    DEFAULT_ADMIN_USERNAME: str = "admin"
    DEFAULT_ADMIN_EMAIL: str = "admin@piezario.local"
    DEFAULT_ADMIN_PASSWORD: str = INSECURE_ADMIN_PASSWORD


settings = Settings()
