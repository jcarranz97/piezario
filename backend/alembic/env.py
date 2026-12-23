"""Alembic environment: the URL and metadata come from the app itself."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

# Import every models module so autogenerate sees all tables.
from app.assets import models as _assets_models  # noqa: F401
from app.audit_log import models as _audit_log_models  # noqa: F401
from app.catalogs import models as _catalogs_models  # noqa: F401
from app.config import settings
from app.customizer import models as _customizer_models  # noqa: F401
from app.database import Base
from app.inventory import models as _inventory_models  # noqa: F401
from app.jobs import models as _jobs_models  # noqa: F401
from app.printers import models as _printers_models  # noqa: F401
from app.projects import models as _projects_models  # noqa: F401
from app.slices import models as _slices_models  # noqa: F401
from app.slicing import models as _slicing_models  # noqa: F401
from app.sources import models as _sources_models  # noqa: F401
from app.tokens import models as _tokens_models  # noqa: F401
from app.uploads import models as _uploads_models  # noqa: F401
from app.users import models as _users_models  # noqa: F401
from app.versions import models as _versions_models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# A URL passed on the command line (-x / tests) wins over the settings.
if not config.get_main_option("sqlalchemy.url"):
    config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, compare_type=True
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
