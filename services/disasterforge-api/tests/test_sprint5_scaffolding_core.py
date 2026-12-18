"""
Sprint 5.5A — Deterministic Scaffolding Engine Core & Safe File Writer Test Suite.

Tests ONLY the scaffolding engine core and its safe filesystem abstraction.
No AI, no database, no REST endpoints, no framework rendering, no subprocesses
(except none — the engine must never spawn one).

All filesystem tests use temporary directories under the host's temp root.
Nothing is ever written to C:\\, the project root, the user home, or the
repository root, and no unrelated user files are touched.

Covers:
    1.   Engine basics (valid spec, empty spec, deterministic ordering, no mutation)
    2.   Workspace handling (acceptance, creation, invalid roots)
    3.   Path security (traversal, absolute, drive, UNC, null, dots, sibling-prefix)
    4.   Symlink safety (destination, parent, workspace-root, normal nesting)
    5.   File writing (UTF-8, parents, deterministic hash, normalized path)
    6.   Existing files (rejected, no silent overwrite, original unchanged)
    7.   Duplicate artifacts (rejected before any write, zero files written)
    8.   Renderer abstraction (injected, failure, inert text)
    9.   Safety (no subprocess/shell/network/LLM capabilities in sources)
   10.   Atomicity (failed preflight = zero files; failed write no corruption)
   11.   Determinism (same input -> same file set / hash / order)
   12.   Scope (no DB models imported, alembic head unchanged)
"""
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from app.schemas.generation_specification import (
    ApplicationMetadata,
    ArtifactSpecification,
    GenerationSpecification,
)
from app.services.scaffolding import (
    ArtifactRenderer,
    DuplicateArtifactPathError,
    ExistingArtifactError,
    RendererUnavailableError,
    SafeFileWriter,
    ScaffoldingEngine,
    ScaffoldingError,
    ScaffoldingPreflightError,
    ScaffoldingResult,
    ScaffoldingSpecificationError,
    StaticTextRenderer,
    UnsafeArtifactPathError,
    UnsafeWorkspaceError,
)
from app.services.scaffolding.errors import ArtifactWriteError
from app.services.scaffolding.filesystem import GeneratedFile, _strictly_within


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _metadata(code="test-app"):
    return ApplicationMetadata(
        name="Test Application",
        description="A deterministic test application.",
        code=code,
        version="1.0",
    )


def _artifact(
    code="app_entry",
    path="core/main.py",
    artifact_type="SOURCE",
    module_code=None,
    language=None,
    dependencies=None,
):
    return ArtifactSpecification(
        code=code,
        path=path,
        artifact_type=artifact_type,
        module_code=module_code,
        language=language,
        dependencies=dependencies,
    )


def _spec(artifacts=None, modules=None):
    return GenerationSpecification(
        schema_version="1.0",
        application=_metadata(),
        modules=modules or [],
        artifacts=artifacts or [],
    )


def _unvalidated_spec(artifacts=None, modules=None):
    """Build a GenerationSpecification WITHOUT running its integrity
    validators.

    The schema contract already rejects duplicate artifact paths, so this is
    the only way to feed a structurally-duplicate specification to the engine
    and prove the scaffolding boundary performs its own defense-in-depth
    duplicate detection without assuming upstream validation happened.
    """
    return GenerationSpecification.model_construct(
        schema_version="1.0",
        application=_metadata(),
        modules=modules or [],
        artifacts=artifacts or [],
    )


class _RecordingRenderer(ArtifactRenderer):
    """Test double that records the artifacts it rendered, in order."""

    def __init__(self, content_map=None):
        self._content_map = content_map or {}
        self.rendered = []

    def render(self, artifact: ArtifactSpecification) -> str:
        self.rendered.append(artifact.code)
        return self._content_map.get(artifact.code, artifact.code)


class _ExplodingRenderer(ArtifactRenderer):
    def __init__(self, exc=None):
        self._exc = exc or RuntimeError("boom")

    def render(self, artifact: ArtifactSpecification) -> str:
        raise self._exc


def _try_link(target, link, target_is_directory):
    """Best-effort creation of a symlink/junction for tests.

    On POSIX and elevated Windows this uses ``os.symlink``. On unprivileged
    Windows it falls back to an NTFS junction (``mklink /J``), which is the
    reparse-point escape the safe writer must defeat. Returns False where the
    host cannot create either form.
    """
    try:
        os.symlink(target, link, target_is_directory=target_is_directory)
        return True
    except (OSError, NotImplementedError, ValueError):
        if os.name != "nt" or not target_is_directory:
            return False
        try:
            import subprocess  # test fixture only; the scaffolder never shells out
            result = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                capture_output=True,
                text=True,
            )
            return result.returncode == 0 and os.path.exists(link)
        except (OSError, ValueError):
            return False


def _walk_relative(root: Path) -> dict:
    """Map of workspace-relative paths -> content bytes, using forward slashes."""
    result = {}
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            full = Path(dirpath) / name
            rel = full.relative_to(root).as_posix()
            result[rel] = full.read_bytes()
    return result


# ===========================================================================
# 1. Engine basics
# ===========================================================================

class TestEngineBasics:
    def test_valid_specification_is_scaffolded(self, tmp_path):
        """A valid spec with artifacts is materialized into the workspace."""
        artifacts = [
            _artifact("main", "core/main.py"),
            _artifact("settings", "core/config/settings.py"),
        ]
        engine = ScaffoldingEngine(StaticTextRenderer())
        result = engine.scaffold(_spec(artifacts), tmp_path / "workspace")

        assert result.workspace == "."
        written = _walk_relative(tmp_path / "workspace")
        assert set(written) == {"core/main.py", "core/config/settings.py"}
        assert written["core/main.py"].decode("utf-8") == "main"

    def test_empty_specification_produces_empty_result(self, tmp_path):
        """A spec with no artifacts scaffolds cleanly to an empty result."""
        engine = ScaffoldingEngine(StaticTextRenderer())
        result = engine.scaffold(_spec([]), tmp_path / "workspace")

        assert result.files == ()
        assert result.workspace == "."
        assert not (tmp_path / "workspace").exists()

    def test_artifact_ordering_is_deterministic_by_path(self, tmp_path):
        """Files are written sorted by path, regardless of spec declaration
        order."""
        artifacts = [
            _artifact("zebra", "z.txt"),
            _artifact("alpha", "a.txt"),
            _artifact("mid", "m/mid.txt"),
            _artifact("another", "a/b.txt"),
        ]
        result = ScaffoldingEngine(_RecordingRenderer()).scaffold(
            _spec(artifacts), tmp_path / "ws"
        )
        paths = [f.path for f in result.files]
        assert paths == sorted(paths)
        assert paths[0] == "a.txt"
        assert paths[1] == "a/b.txt"
        assert paths[2] == "m/mid.txt"
        assert paths[3] == "z.txt"

    def test_specification_not_mutated(self, tmp_path):
        """Scaffolding never mutates the supplied specification."""
        artifacts = [
            _artifact("main", "core/main.py"),
            _artifact("settings", "core/config/settings.py"),
        ]
        spec = _spec(artifacts)
        before = spec.model_dump(mode="json")
        ScaffoldingEngine(StaticTextRenderer()).scaffold(spec, tmp_path / "ws")
        after = spec.model_dump(mode="json")
        assert before == after


# ===========================================================================
# 2. Workspace handling
# ===========================================================================

class TestWorkspace:
    def test_workspace_accepts_path_and_str(self, tmp_path):
        """Both Path and str workspace roots are accepted."""
        engine = ScaffoldingEngine(StaticTextRenderer())
        r1 = engine.scaffold(_spec([_artifact("a", "a.txt")]), tmp_path / "ws1")
        r2 = engine.scaffold(_spec([_artifact("a", "a.txt")]), str(tmp_path / "ws2"))
        assert r1.files[0].path == r2.files[0].path

    def test_missing_workspace_is_created(self, tmp_path):
        """A workspace that does not yet exist is created on write."""
        target = tmp_path / "does" / "not" / "exist"
        engine = ScaffoldingEngine(StaticTextRenderer())
        engine.scaffold(_spec([_artifact("a", "nested/a.py")]), target)
        assert (target / "nested" / "a.py").exists()

    def test_nested_workspace_auto_created(self, tmp_path):
        """Deep workspace paths are created automatically."""
        target = tmp_path / "a" / "b" / "c" / "ws"
        ScaffoldingEngine(StaticTextRenderer()).scaffold(
            _spec([_artifact("a", "x.py")]), target
        )
        assert (target / "x.py").exists()

    def test_invalid_workspace_rejected(self, tmp_path):
        """None, empty, and identity-path workspace roots are rejected."""
        engine = ScaffoldingEngine(StaticTextRenderer())
        for bad in (None, "", ".", ".."):
            with pytest.raises(UnsafeWorkspaceError):
                engine.scaffold(_spec([_artifact("a", "a.py")]), bad)


# ===========================================================================
# 3. Path security
# ===========================================================================

class TestPathSecurity:
    def test_normal_relative_path_written_beneath_workspace(self, tmp_path):
        """A normal relative path lands exactly beneath the workspace."""
        writer = SafeFileWriter(tmp_path / "ws")
        written = writer.write_text("src/main.py", "print('hi')\n")
        assert written.path == "src/main.py"
        assert (tmp_path / "ws" / "src" / "main.py").exists()

    @pytest.mark.parametrize("attack", [
        "../secret.txt",
        "../../secret.txt",
        "..\\..\\secret.txt",
        "a/../../secret.txt",
        "a\\..\\..\\secret.txt",
    ])
    def test_parent_traversal_rejected(self, tmp_path, attack):
        """Any '..'-style traversal is rejected."""
        writer = SafeFileWriter(tmp_path / "ws")
        with pytest.raises(UnsafeArtifactPathError):
            writer.write_text(attack, "nope")

    @pytest.mark.parametrize("attack", [
        "/etc/passwd",
        "/secret.txt",
    ])
    def test_absolute_posix_path_rejected(self, tmp_path, attack):
        with pytest.raises(UnsafeArtifactPathError):
            SafeFileWriter(tmp_path / "ws").write_text(attack, "nope")

    @pytest.mark.parametrize("attack", [
        "C:\\secret.txt",
        "C:/secret.txt",
        "c:/windows/win.ini",
        "D:\\dir\\file.py",
    ])
    def test_windows_drive_path_rejected(self, tmp_path, attack):
        with pytest.raises(UnsafeArtifactPathError):
            SafeFileWriter(tmp_path / "ws").write_text(attack, "nope")

    @pytest.mark.parametrize("attack", [
        "\\\\server\\share\\file.py",
        "//server/share/file.py",
    ])
    def test_unc_path_rejected(self, tmp_path, attack):
        with pytest.raises(UnsafeArtifactPathError):
            SafeFileWriter(tmp_path / "ws").write_text(attack, "nope")

    def test_null_byte_rejected(self, tmp_path):
        with pytest.raises(UnsafeArtifactPathError):
            SafeFileWriter(tmp_path / "ws").write_text("bad\x00.py", "nope")

    def test_dot_segment_rejected(self, tmp_path):
        """Bare '.' segments are rejected."""
        writer = SafeFileWriter(tmp_path / "ws")
        for attack in ("./file.py", "a/./file.py", "a/."):
            with pytest.raises(UnsafeArtifactPathError):
                writer.write_text(attack, "nope")

    def test_dotdot_segment_rejected(self, tmp_path):
        """A nested '..' segment is rejected even when it stays inside."""
        with pytest.raises(UnsafeArtifactPathError):
            SafeFileWriter(tmp_path / "ws").write_text("a/../file.py", "nope")

    def test_sibling_prefix_containment_attack_rejected(self):
        """generated/app2/ must not be treated as a child of generated/app/."""
        sibling = Path("E:/generated/app2/x.py")
        child = Path("E:/generated/app/x.py")
        parent = Path("E:/generated/app")
        assert _strictly_within(child, parent) is True
        assert _strictly_within(sibling, parent) is False


# ===========================================================================
# 4. Symlink safety
# ===========================================================================

class TestSymlinkSafety:
    def test_symlinked_destination_rejected(self, tmp_path):
        """A destination reached through an existing symlink is rejected."""
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("secret", encoding="utf-8")

        ws = tmp_path / "ws"
        ws.mkdir()
        if not _try_link(outside, ws / "link", target_is_directory=True):
            pytest.skip("symlinks unsupported on this host")

        writer = SafeFileWriter(ws)
        with pytest.raises(UnsafeArtifactPathError):
            writer.write_text("link/secret.txt", "overwrite")

    def test_symlinked_parent_directory_rejected(self, tmp_path):
        """A write whose parent directory is an escaping symlink is rejected."""
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "x.txt").write_text("secret", encoding="utf-8")

        ws = tmp_path / "ws"
        ws.mkdir()
        if not _try_link(outside, ws / "parent", target_is_directory=True):
            pytest.skip("symlinks unsupported on this host")

        writer = SafeFileWriter(ws)
        with pytest.raises((UnsafeArtifactPathError, UnsafeWorkspaceError)):
            writer.write_text("parent/x.txt", "overwrite")

    def test_symlinked_workspace_root_resolves_contained(self, tmp_path):
        """A workspace root that is itself a symlink resolves to its real
        target; writes remain contained within the resolved target."""
        real = tmp_path / "real_ws"
        real.mkdir()
        link_root = tmp_path / "ws_link"
        if not _try_link(real, link_root, target_is_directory=True):
            pytest.skip("symlinks unsupported on this host")

        writer = SafeFileWriter(link_root)
        written = writer.write_text("src/a.py", "payload")
        assert (real / "src" / "a.py").exists()
        assert (real / "src" / "a.py").read_text(encoding="utf-8") == "payload"
        assert written.path == "src/a.py"

    def test_normal_nested_directories_succeed(self, tmp_path):
        """Plain nested directories without symlinks scaffold normally."""
        writer = SafeFileWriter(tmp_path / "ws")
        result = writer.write_text("a/b/c/deep.py", "x")
        assert result.path == "a/b/c/deep.py"
        assert (tmp_path / "ws" / "a" / "b" / "c" / "deep.py").exists()


# ===========================================================================
# 5. File writing
# ===========================================================================

class TestFileWriting:
    def test_utf8_content_written_exactly(self, tmp_path):
        """Multi-byte UTF-8 content round-trips exactly."""
        content = "héllo wörld — ナイス 🚀\nкафедра"
        result = SafeFileWriter(tmp_path / "ws").write_text("doc/readme.md", content)
        written = (tmp_path / "ws" / "doc" / "readme.md").read_bytes()
        assert written == content.encode("utf-8")
        assert written.decode("utf-8") == content

    def test_parent_directories_created(self, tmp_path):
        SafeFileWriter(tmp_path / "ws").write_text("x/y/z/f.py", "f")
        assert (tmp_path / "ws" / "x" / "y" / "z" / "f.py").is_file()

    def test_content_hash_deterministic(self, tmp_path):
        """Same content -> same SHA-256 hash and size."""
        writer = SafeFileWriter(tmp_path / "ws")
        r1 = writer.write_text("a.txt", "same content")
        r2 = writer.write_text("b/b.txt", "same content")
        assert r1.content_hash == r2.content_hash
        assert r1.size == r2.size
        assert r1.content_hash == r1.content_hash

    def test_returned_path_is_normalized_relative(self, tmp_path):
        """Written result uses a normalized, workspace-relative path."""
        result = SafeFileWriter(tmp_path / "ws").write_text(
            r"src\main.py", "x"
        )
        assert result.path == "src/main.py"
        assert not result.path.startswith("/")
        assert ":" not in result.path.split("/")[0]

    def test_generated_file_is_frozen_and_hash_is_sha256(self, tmp_path):
        g = SafeFileWriter(tmp_path / "ws").write_text("a.txt", "abc")
        assert isinstance(g.content_hash, str)
        assert len(g.content_hash) == 64
        with pytest.raises(AttributeError):
            g.size = 999  # type: ignore[misc]


# ===========================================================================
# 6. Existing files
# ===========================================================================

class TestExistingFiles:
    def test_existing_artifact_rejected(self, tmp_path):
        """A second write to the same destination is rejected."""
        writer = SafeFileWriter(tmp_path / "ws")
        writer.write_text("a.txt", "first")
        with pytest.raises(ExistingArtifactError):
            writer.write_text("a.txt", "second")

    def test_no_silent_overwrite(self, tmp_path):
        """Overwriting is never performed silently."""
        writer = SafeFileWriter(tmp_path / "ws")
        writer.write_text("a.txt", "original")
        with pytest.raises(ExistingArtifactError):
            writer.write_text("a.txt", "replacement")
        assert (tmp_path / "ws" / "a.txt").read_text(encoding="utf-8") == "original"

    def test_failed_overwrite_leaves_original_unchanged(self, tmp_path):
        """A rejected overwrite leaves the existing file byte-for-byte intact
        and creates no temp residue."""
        writer = SafeFileWriter(tmp_path / "ws")
        writer.write_text("a.txt", "original content")
        with pytest.raises(ExistingArtifactError):
            writer.write_text("a.txt", "altered content")
        assert (tmp_path / "ws" / "a.txt").read_text(encoding="utf-8") == "original content"
        assert _walk_relative(tmp_path / "ws") == {"a.txt": b"original content"}


# ===========================================================================
# 7. Duplicate artifacts
# ===========================================================================

class TestDuplicateArtifacts:
    def test_duplicate_paths_rejected_by_engine(self, tmp_path):
        """Two artifacts resolving to the same path fail preflight."""
        artifacts = [
            _artifact("a", "src/main.py"),
            _artifact("b", "src/main.py"),
        ]
        with pytest.raises(DuplicateArtifactPathError):
            ScaffoldingEngine(StaticTextRenderer()).scaffold(
                _unvalidated_spec(artifacts), tmp_path / "ws"
            )

    def test_duplicate_mixed_separators_rejected(self, tmp_path):
        """The same logical path spelled with / vs \\ is a duplicate."""
        artifacts = [
            _artifact("a", "src/main.py"),
            _artifact("b", "src\\main.py"),
        ]
        with pytest.raises(DuplicateArtifactPathError):
            ScaffoldingEngine(StaticTextRenderer()).scaffold(
                _unvalidated_spec(artifacts), tmp_path / "ws"
            )

    def test_duplicate_detected_before_any_write(self, tmp_path):
        """Preflight duplicate detection happens before the first write."""
        artifacts = [
            _artifact("aaa", "same.py"),
            _artifact("zzz", "same.py"),
        ]
        target = tmp_path / "ws"
        with pytest.raises(DuplicateArtifactPathError):
            ScaffoldingEngine(StaticTextRenderer()).scaffold(
                _unvalidated_spec(artifacts), target
            )
        assert not target.exists()

    def test_conflicting_artifact_and_module_order_ignored(self, tmp_path):
        """Only structural duplicates fail; distinct paths always pass."""
        artifacts = [
            _artifact("a", "same.py"),
            _artifact("b", "other.py"),
            _artifact("c", "settings.json"),
        ]
        result = ScaffoldingEngine(StaticTextRenderer()).scaffold(
            _spec(artifacts), tmp_path / "ws"
        )
        assert len(result.files) == 3


# ===========================================================================
# 8. Renderer abstraction
# ===========================================================================

class TestRendererAbstraction:
    def test_injected_renderer_invoked_deterministically(self, tmp_path):
        """The injected renderer is invoked once per artifact in sorted
        order."""
        renderer = _RecordingRenderer({"a": "A body", "b": "B body"})
        artifacts = [
            _artifact("b", "z/late.txt"),
            _artifact("a", "a/early.txt"),
        ]
        result = ScaffoldingEngine(renderer).scaffold(_spec(artifacts), tmp_path / "ws")
        assert renderer.rendered == ["a", "b"]
        written = _walk_relative(tmp_path / "ws")
        assert written["a/early.txt"] == b"A body"
        assert written["z/late.txt"] == b"B body"

    def test_renderer_failure_becomes_controlled_scaffolding_error(self, tmp_path):
        """A renderer exception becomes a ScaffoldingPreflightError, never a
        raw RuntimeError."""
        engine = ScaffoldingEngine(_ExplodingRenderer(RuntimeError("boom")))
        with pytest.raises(ScaffoldingPreflightError) as excinfo:
            engine.scaffold(
                _spec([_artifact("a", "a.py")]), tmp_path / "ws"
            )
        assert isinstance(excinfo.value, ScaffoldingError)
        assert "RuntimeError" in str(excinfo.value)
        assert "boom" not in str(excinfo.value)

    def test_renderer_failure_writes_zero_files(self, tmp_path):
        """A renderer failing in preflight leaves the workspace untouched."""
        target = tmp_path / "ws"
        engine = ScaffoldingEngine(_ExplodingRenderer())
        with pytest.raises(ScaffoldingPreflightError):
            engine.scaffold(_spec([_artifact("a", "a.py")]), target)
        assert not target.exists()

    def test_renderer_output_treated_as_inert_text(self, tmp_path):
        """Shell/Python-looking renderer output is written verbatim as data —
        never executed."""
        dangerous = (
            "import os\nos.system('whoami')\n"
            "print(__import__('subprocess').run(['id']))\n"
        )
        result = ScaffoldingEngine(
            _RecordingRenderer({"a": dangerous})
        ).scaffold(_spec([_artifact("a", "exec.py")]), tmp_path / "ws")
        written = _walk_relative(tmp_path / "ws")
        assert written["exec.py"].decode("utf-8") == dangerous
        assert result.files[0].size == len(dangerous.encode("utf-8"))


# ===========================================================================
# 9. Safety
# ===========================================================================

class TestNoExecutionCapability:
    def test_no_subprocess_or_shell_capability_in_sources(self):
        """The scaffolding package imports no process-execution modules and
        makes no executable shell calls."""
        forbidden_imports = {"subprocess", "socket"}
        forbidden_calls = {"system", "popen", "exec", "spawn",
                           "create_subprocess_exec"}
        for name, module in _scaffolding_modules():
            forbidden = _find_capabilities(module, forbidden_imports,
                                           forbidden_calls)
            assert not forbidden, (
                f"{name} exposes forbidden execution capability: {forbidden}"
            )

    def test_no_network_or_llm_capability_in_sources(self):
        """The scaffolding package imports no network or LLM client modules."""
        forbidden_imports = {
            "httpx", "requests", "urllib", "socket", "aiohttp", "http",
            "google", "openai", "anthropic", "gemini",
        }
        forbidden_calls = {"urlopen", "request", "chat", "generate_content"}
        for name, module in _scaffolding_modules():
            forbidden = _find_capabilities(module, forbidden_imports,
                                           forbidden_calls)
            assert not forbidden, (
                f"{name} exposes forbidden network/LLM capability: {forbidden}"
            )


def _scaffolding_modules():
    root = _scaffolding_root()
    for name in ("__init__.py", "errors.py", "filesystem.py", "engine.py"):
        source = (root / name).read_text(encoding="utf-8")
        yield name, _module_imports(source)


def _scaffolding_root() -> Path:
    return Path(__file__).resolve().parent.parent / "app" / "services" / "scaffolding"


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _module_imports(source: str):
    extra = {"import": set(), "call": set()}

    def _record_import(node):
        for alias in node.names:
            extra["import"].add(alias.name.split(".")[0])

    def _record_from(node):
        if node.module:
            extra["import"].add(node.module.split(".")[0])
        for alias in node.names:
            extra["import"].add(alias.name.split(".")[0])

    tree = _safe_parse(source)
    if tree is None:
        return extra
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            _record_import(node)
        elif isinstance(node, ast.ImportFrom):
            _record_from(node)
        elif isinstance(node, ast.Call):
            parts = _call_name_parts(node.func)
            if parts:
                extra["call"].add(".".join(parts))
                extra["call"].add(parts[-1])
    return extra


def _call_name_parts(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return list(reversed(parts))


def _safe_parse(source: str):
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError):
        return None


def _find_capabilities(module, forbidden_imports, forbidden_calls):
    found = set()
    found |= set(module["import"]) & forbidden_imports
    found |= module["call"] & forbidden_calls
    return found


# ===========================================================================
# 10. Atomicity
# ===========================================================================

class TestAtomicity:
    def test_failed_preflight_writes_zero_files(self, tmp_path):
        """A spec that fails preflight creates no files and no directories."""
        target = tmp_path / "ws"
        engine = ScaffoldingEngine(_ExplodingRenderer())
        with pytest.raises(ScaffoldingPreflightError):
            engine.scaffold(
                _spec([_artifact("a", "a.py"), _artifact("b", "b.py")]),
                target,
            )
        assert not target.exists()

    def test_failed_individual_write_leaves_no_corrupt_target(self, tmp_path):
        """If a parent component is a file, the write fails and the original
        file is untouched, with no temp-file residue."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "lock").write_text("keep me", encoding="utf-8")

        writer = SafeFileWriter(ws)
        with pytest.raises(ArtifactWriteError):
            writer.write_text("lock/x.txt", "nope")

        assert (ws / "lock").read_text(encoding="utf-8") == "keep me"
        for leftover in ("lock/.scaffold-x.txt.tmp",):
            assert not (ws / leftover).exists()
        assert _walk_relative(ws) == {"lock": b"keep me"}

    def test_failed_write_when_destination_is_directory(self, tmp_path):
        """A destination that already exists as a directory is rejected
        unchanged."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "dir").mkdir()

        with pytest.raises(ExistingArtifactError):
            SafeFileWriter(ws).write_text("dir", "nope")
        assert (ws / "dir").is_dir()


# ===========================================================================
# 11. Determinism
# ===========================================================================

class TestDeterminism:
    def test_same_input_same_renderer_yields_identical_file_set(self, tmp_path):
        """Two runs with identical inputs produce identical files + hashes."""
        artifacts = [
            _artifact("main", "core/main.py"),
            _artifact("settings", "core/config/settings.py"),
        ]
        specs = [_spec(artifacts), _spec(artifacts)]
        results = [
            ScaffoldingEngine(_RecordingRenderer({"main": "body1"})).scaffold(
                spec, tmp_path / f"ws{i}"
            )
            for i, spec in enumerate(specs)
        ]
        assert [f.as_dict() for f in results[0].files] == [
            f.as_dict() for f in results[1].files
        ]
        assert _walk_relative(tmp_path / "ws0") == _walk_relative(tmp_path / "ws1")

    def test_same_content_same_hash(self, tmp_path):
        writer = SafeFileWriter(tmp_path / "ws")
        g1 = writer.write_text("a/f1.txt", "deterministic bytes")
        g2 = writer.write_text("b/f2.txt", "deterministic bytes")
        assert g1.content_hash == g2.content_hash
        assert g1.size == g2.size

    def test_result_file_order_stable_and_relative(self, tmp_path):
        """Result order equals sorted-path order and contains only normalized
        relative paths."""
        artifacts = [
            _artifact("c", "w.txt"),
            _artifact("a", "a.txt"),
            _artifact("b", "m/b.txt"),
        ]
        result = ScaffoldingEngine(StaticTextRenderer()).scaffold(
            _spec(artifacts), tmp_path / "ws"
        )
        assert [f.path for f in result.files] == ["a.txt", "m/b.txt", "w.txt"]
        assert result.as_dict()["workspace"] == "."
        for f in result.files:
            assert not f.path.startswith("/")
            assert not re.match(r"^[a-zA-Z]:", f.path)
            assert ".." not in f.path.split("/")


# ===========================================================================
# 12. Scope
# ===========================================================================

class TestScope:
    def test_scaffolding_package_imports_no_db_or_models(self):
        """The scaffolding package never imports DB models, repositories, or
        the ORM — no database mutation is possible through it."""
        root = Path(_scaffolding_root())
        for source in root.glob("*.py"):
            text = source.read_text(encoding="utf-8")
            for token in ("sqlalchemy", "AsyncSession", "app.models",
                          "app.repositories", "app.db", "ApplicationGeneration",
                          "application_generation", "asyncpg"):
                assert token not in text, (
                    f"{source.name} must not import {token!r}"
                )

    def test_scaffolding_imports_nothing_from_generation_service(self, tmp_path):
        """The scaffolding package is decoupled from the generation lifecycle:
        a fresh interpreter that imports only ``app.services.scaffolding``
        loads NO generation-persistence modules.

        An in-process ``sys.modules`` check would be order-dependent in a
        shared pytest session, so the probe runs in a tiny subprocess. This is
        test infrastructure; the scaffolder sources themselves are proven
        subprocess-free by the AST capability tests above.
        """
        probe = (
            "import sys\n"
            "import app.services.scaffolding\n"
            "pulled = sorted(\n"
            "    m for m in sys.modules\n"
            "    if 'application_generation' in m\n"
            ")\n"
            "print('@@@', ','.join(pulled))\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", probe],
            capture_output=True,
            text=True,
            cwd=str(_repo_root()),
        )
        assert result.returncode == 0, result.stderr
        assert "@@@" in result.stdout, f"probe produced no output: {result.stdout}"
        pulled = result.stdout.split("@@@", 1)[1].strip()
        assert pulled == "", f"scaffolding import pulled in: {pulled}"

    def test_no_new_alembic_head(self):
        """The alembic graph must have exactly one head: 7a3e5b91c2d4."""
        versions_dir = (
            Path(__file__).resolve().parent.parent / "alembic" / "versions"
        )
        revisions = {}
        for path in versions_dir.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            rev_m = re.search(r"revision[^\n]*=\s*['\"]([^'\"]+)['\"]", text)
            if not rev_m:
                continue
            rev = rev_m.group(1)
            down_m = re.search(
                r"down_revision[^\n]*=\s*(?:['\"]([^'\"]+)['\"]|None)",
                text,
            )
            down = down_m.group(1) if (down_m and down_m.group(1)) else None
            revisions[rev] = down
        parents = {down for down in revisions.values() if down}
        assert parents.issubset(revisions), (
            "alembic graph references an unknown parent revision"
        )
        heads = set(revisions) - parents
        assert heads == {"7a3e5b91c2d4"}

    def test_scaffolding_result_is_deterministic_and_secret_free(self, tmp_path):
        """ScaffoldingResult contains no timestamps, no env vars, no secrets,
        and no host-absolute paths."""
        result = ScaffoldingEngine(StaticTextRenderer()).scaffold(
            _spec([_artifact("a", "a.py")]), tmp_path / "ws"
        )
        payload = result.as_dict()
        flat = json_dumps(payload)
        for token in ("created_at", "updated_at", "timestamp", "os.environ",
                      "api_key", "password", "token", "\\\\", "C:/", "C:\\",
                      "E:/", "E:\\"):
            assert token not in flat, f"forbidden token {token!r} found"
        assert payload["files"][0]["path"] == "a.py"


def json_dumps(data) -> str:
    import json
    return json.dumps(data)


# ===========================================================================
# 13. Atomic write mechanics (explicit boundary checks)
# ===========================================================================

class TestAtomicWriteMechanics:
    def test_immediate_duplicate_engine_run_is_identical(self, tmp_path):
        """Two sequential engine runs into different workspaces return the same
        deterministic result."""
        artifacts = [
            _artifact("a", "x/a.py"),
            _artifact("b", "y/b.py"),
        ]
        e1 = ScaffoldingEngine(StaticTextRenderer()).scaffold(
            _spec(artifacts), tmp_path / "r1"
        )
        e2 = ScaffoldingEngine(StaticTextRenderer()).scaffold(
            _spec(artifacts), tmp_path / "r2"
        )
        assert e1.as_dict() == e2.as_dict()

    def test_invalid_specification_type_rejected(self, tmp_path):
        """Passing a non-GenerationSpecification is rejected structurally."""
        engine = ScaffoldingEngine(StaticTextRenderer())
        with pytest.raises(ScaffoldingSpecificationError):
            engine.scaffold(
                {"application": {"code": "x"}},  # type: ignore[arg-type]
                tmp_path / "ws",
            )

    def test_renderer_missing_is_a_controlled_error(self, tmp_path):
        """An engine without a renderer fails with RendererUnavailableError."""
        with pytest.raises(RendererUnavailableError):
            ScaffoldingEngine(None).scaffold(
                _spec([_artifact("a", "a.py")]), tmp_path / "ws"
            )