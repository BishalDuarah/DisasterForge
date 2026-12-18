import sys
from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from app.core.config import settings

# Determine if SQL statements should be logged based on environment
echo_sql = settings.APP_ENV == "development"


def _runtime_database_url() -> str:
    if "pytest" in sys.modules and settings.async_test_database_url:
        return settings.async_test_database_url
    return settings.async_database_url


# Create the async engine.
# Use NullPool in pytest to avoid closed loop issues with pooled connections.
if "pytest" in sys.modules:
    engine = create_async_engine(
        _runtime_database_url(),
        echo=False,
        future=True,
        poolclass=NullPool
    )
else:
    engine = create_async_engine(
        _runtime_database_url(),
        echo=echo_sql,
        future=True,
        pool_pre_ping=True
    )

# Create the async session factory
async_session_maker = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)

async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency to yield an async database session.
    Automatically handles committing, rollback on exception, and session closing.
    """
    async with async_session_maker() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
