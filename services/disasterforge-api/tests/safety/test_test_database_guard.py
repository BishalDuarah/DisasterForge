import ast
import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.hermetic

TESTS_DIR = Path(__file__).resolve().parents[1]
ROOT_CONFTEST = TESTS_DIR / "conftest.py"


def _load_root_conftest():
    spec = importlib.util.spec_from_file_location(
        "disasterforge_root_conftest",
        ROOT_CONFTEST,
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _Item:
    def __init__(self, hermetic: bool = False):
        self._hermetic = hermetic

    def get_closest_marker(self, name):
        if name == "hermetic" and self._hermetic:
            return object()
        return None


def test_runtest_hook_guards_non_hermetic_tests(monkeypatch):
    root_conftest = _load_root_conftest()
    calls = []
    monkeypatch.setattr(
        root_conftest,
        "_assert_safe_test_database",
        lambda: calls.append(True),
    )

    root_conftest.pytest_runtest_setup(_Item())

    assert calls == [True]


def test_runtest_hook_allows_hermetic_tests(monkeypatch):
    root_conftest = _load_root_conftest()
    calls = []
    monkeypatch.setattr(
        root_conftest,
        "_assert_safe_test_database",
        lambda: calls.append(True),
    )

    root_conftest.pytest_runtest_setup(_Item(hermetic=True))

    assert calls == []


@pytest.mark.parametrize(
    "relative_path",
    [
        "config/conftest.py",
        "mock_provider/conftest.py",
        "safety/conftest.py",
    ],
)
def test_nested_conftests_do_not_shadow_cleanup_fixture(relative_path):
    source = (TESTS_DIR / relative_path).read_text(encoding="utf-8")
    tree = ast.parse(source)
    function_names = {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    assert "clean_db_fixture" not in function_names
