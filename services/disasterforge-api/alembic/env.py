import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

# Import our settings and base metadata
from app.core.config import settings
from app.db.base import Base
from app.models.user import User
from app.models.organization import Organization, OrganizationMembership
from app.models.project import Project, ProjectMembership
from app.models.requirement import Requirement
from app.models.user_story import UserStory, AcceptanceCriterion
from app.models.actor import ProjectActor
from app.models.use_case import UseCase, use_case_requirements
from app.models.generation import RequirementGeneration
from app.models.architecture import (
    Architecture,
    ArchitectureComponent,
    ComponentRelationship,
    ArchitectureDataEntity,
    ArchitectureApi,
    ArchitectureDecision,
    ArchitectureGeneration
)
from app.models.plan import (
    ProjectPlan,
    ProjectMilestone,
    ProjectEpic,
    ProjectTask,
    ProjectTaskDependency,
    ProjectPlanGeneration
)
from app.models.application import (
    Application,
    ApplicationModule,
    ApplicationArtifact
)
from app.models.template import (
    ApplicationTemplate,
    TechnologyProfile,
    application_template_profiles
)
from app.models.application_generation import ApplicationGeneration

# This is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set the target metadata for autogenerate support
target_metadata = Base.metadata

# Override the database URL dynamically with the configured async database URL
config.set_main_option("sqlalchemy.url", settings.async_database_url)

def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)

    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = settings.async_database_url

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
