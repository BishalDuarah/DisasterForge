from pathlib import Path
from typing import Annotated, List, Union
from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

# The canonical environment file lives at the DisasterForge repository root,
# four directories above this module:
#   services/disasterforge-api/app/core/config.py
# Resolve it from the module location instead of the process working directory
# so configuration loading is deterministic regardless of where the service is
# launched from.
REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
REPOSITORY_ENV_FILE = REPOSITORY_ROOT / ".env"


def normalize_async_database_url(url: str) -> str:
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPOSITORY_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore"
    )

    APP_ENV: str = "development"
    APP_VERSION: str = "0.1.0"

    # Database Configuration
    DATABASE_HOST: str = "localhost"
    DATABASE_PORT: int = 5432
    DATABASE_NAME: str = "disasterforge"
    DATABASE_USER: str = "postgres"
    DATABASE_PASSWORD: str = "postgres_dev_password_change_me"
    DATABASE_URL: str | None = None
    TEST_DATABASE_URL: str | None = None

    # CORS Origins (Comma-separated string in .env). NoDecode keeps the raw
    # string (the canonical repo-root .env uses a CSV value) so the validator
    # below can split it; pydantic-settings would otherwise JSON-decode this
    # List field and reject the CSV as invalid JSON.
    CORS_ORIGINS: Annotated[List[str], NoDecode] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Security Configuration
    JWT_SECRET_KEY: str = "dev_jwt_secret_key_change_me_to_something_secure_32_chars"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # LLM Settings
    LLM_PROVIDER: str = "gemini"
    LLM_MODEL: str = "gemini-2.5-pro"
    LLM_API_KEY: str = ""

    # Application Generation Workspace
    WORKSPACE_ROOT: str = "generation_workspaces"

    # Artifact inspection safety: a single artifact text payload is never
    # read (nor rendered) beyond this many bytes. Keeps the read-only
    # inspector bounded and the API response payloads small.
    ARTIFACT_CONTENT_MAX_BYTES: int = 262144

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            return [item.strip() for item in v.split(",") if item.strip()]
        return v

    @property
    def async_database_url(self) -> str:
        """
        Returns the async database URL. If a URL is explicitly defined,
        it ensures the asyncpg driver prefix is included.
        """
        if self.DATABASE_URL:
            return normalize_async_database_url(self.DATABASE_URL)

        return (
            f"postgresql+asyncpg://{self.DATABASE_USER}:{self.DATABASE_PASSWORD}"
            f"@{self.DATABASE_HOST}:{self.DATABASE_PORT}/{self.DATABASE_NAME}"
        )

    @property
    def async_test_database_url(self) -> str | None:
        if not self.TEST_DATABASE_URL:
            return None
        return normalize_async_database_url(self.TEST_DATABASE_URL)


settings = Settings()
