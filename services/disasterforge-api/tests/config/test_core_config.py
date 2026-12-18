"""
Focused tests for deterministic loading of the canonical repository-root .env.

Regression context: the backend used ``env_file=".env"``, which resolves
relative to the process working directory. Launched from
``services/disasterforge-api`` (the normal FastAPI startup directory) the
repository-root .env was never loaded, so ``LLM_API_KEY`` silently fell back to
the default empty string and the Gemini provider reported the key missing.

These tests prove the config module resolves the root .env from its own file
location (not the CWD) and that toggling the CWD cannot silence the key back to
the default. No secret values are printed or stored here.
"""

from pathlib import Path

import dotenv
import pytest

from app.core import config
from app.core.config import REPOSITORY_ENV_FILE, Settings

pytestmark = pytest.mark.hermetic

# tests/config/test_core_config.py -> E:/DisasterForge/services/disasterforge-api/tests/config
TEST_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TEST_DIR.parent.parent  # services/disasterforge-api
REPO_ROOT = BACKEND_DIR.parent.parent  # E:/DisasterForge
ROOT_ENV_FILE = REPO_ROOT / ".env"


@pytest.fixture(autouse=True)
def _isolation_from_shell_env(monkeypatch):
    """Hide shell environment variables so they cannot mask dotenv behavior."""
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)


def _root_env_key() -> str:
    """Returns the LLM_API_KEY declared in the root .env (never printed)."""
    if not ROOT_ENV_FILE.exists():
        pytest.skip("Canonical repository-root .env is not present.")
    values = dotenv.dotenv_values(str(ROOT_ENV_FILE))
    key = values.get("LLM_API_KEY", "")
    if not key:
        pytest.skip("Root .env does not configure a non-empty LLM_API_KEY.")
    return key


def test_config_resolves_repository_root_env():
    assert REPOSITORY_ENV_FILE == ROOT_ENV_FILE
    assert REPOSITORY_ENV_FILE.is_absolute()


def test_env_file_resolution_does_not_depend_on_cwd(monkeypatch, tmp_path):
    resolved_before = REPOSITORY_ENV_FILE.resolve()
    monkeypatch.chdir(BACKEND_DIR)
    assert REPOSITORY_ENV_FILE.resolve() == resolved_before
    monkeypatch.chdir(tmp_path)
    assert REPOSITORY_ENV_FILE.resolve() == resolved_before


def test_model_config_env_file_points_to_repository_root():
    assert Settings.model_config["env_file"] == REPOSITORY_ENV_FILE


def test_cors_origins_csv_is_parsed_from_root_env():
    _root_env_key()  # ensure the root .env exists before relying on it below
    values = dotenv.dotenv_values(str(ROOT_ENV_FILE))
    csv = values.get("CORS_ORIGINS")
    if not csv:
        pytest.skip("Root .env does not configure CORS_ORIGINS.")
    loaded = Settings()
    expected_list = [item.strip() for item in csv.split(",") if item.strip()]
    assert loaded.CORS_ORIGINS == expected_list


def test_root_env_loaded_from_backend_working_directory(monkeypatch):
    expected_key = _root_env_key()
    monkeypatch.chdir(BACKEND_DIR)  # the startup directory that originally failed
    loaded = Settings()
    assert loaded.LLM_API_KEY != ""
    assert loaded.LLM_API_KEY == expected_key


def test_root_env_loaded_from_unrelated_cwd(monkeypatch, tmp_path):
    expected_key = _root_env_key()
    monkeypatch.chdir(tmp_path)  # far away from both repo root and backend
    loaded = Settings()
    assert loaded.LLM_API_KEY == expected_key


def test_no_silent_fallback_to_default_key_across_cwds(monkeypatch, tmp_path):
    expected_key = _root_env_key()
    monkeypatch.chdir(BACKEND_DIR)
    from_backend = Settings()
    monkeypatch.chdir(tmp_path)
    from_tmp = Settings()
    assert from_backend.LLM_API_KEY == from_tmp.LLM_API_KEY == expected_key
    assert from_backend.LLM_API_KEY != ""


def test_no_backend_local_env_required():
    assert not (BACKEND_DIR / ".env").exists()