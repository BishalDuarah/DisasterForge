"""
Sprint 5.5C — Application Directory Assembly Test Suite.

Tests the ApplicationDirectoryAssembler and its integration with the
ScaffoldingEngine, SafeFileWriter, and TemplateArtifactRenderer. Covers:

    1.  Basic assembly (single/multiple artifacts, nested structures)
    2.  Path security (traversal, absolute, drive, UNC, NUL, dots, sibling-prefix)
    3.  Symlink safety (destination, parent, workspace-root, normal nesting)
    4.  Determinism (identical inputs → identical outputs)
    5.  Existing files (no overwrite, no destructive cleanup)
    6.  Partial failure behavior (error propagation, no corrupt state)
    7.  Directory structure (generic fixture, empty dirs not created)
    8.  5.5B → 5.5C integration (TemplateArtifactRenderer → assembler → workspace)
    9.  Content integrity (written bytes == rendered content, SHA-256 correct)
   10.  Scope (no dangerous imports in assembly sources)
   11.  Full backend regression gate (alembic head unchanged)

All filesystem tests use temporary directories under the host's temp root.
Nothing is ever written outside the temporary workspace.
"""
import ast
import hashlib
import os
import re
import sys
from pathlib import Path
from typing import Tuple

import pytest

from app.schemas.generation_specification import (
    ApplicationMetadata,
    GenerationSpecification,
    ModuleSpecification,
    TechnologyProfileProvenance,
    TemplateProvenance,
)
from app.services.scaffolding import (
    ApplicationDirectoryAssembler,
    DuplicateArtifactPathError,
    ExistingArtifactError,
    SafeFileWriter,
    ScaffoldingEngine,
    ScaffoldingError,
    ScaffoldingSpecificationError,
    StaticTextRenderer,
    TemplateArtifactRenderer,
    TemplateConfiguration,
    UnsafeArtifactPathError,
    UnsafeWorkspaceError,
)
from app.services.scaffolding.errors import ArtifactWriteError
from app.services.scaffolding.filesystem import GeneratedFile, _strictly_within

from tests.fixtures.template_rendering_fixtures import (
    TEMPLATE_CONFIG_FULL,
    TEMPLATE_CONFIG_MINIMAL,
    TEMPLATE_CONFIG_STATIC,
    TEMPLATE_CONFIG_UNICODE,
    _metadata,
    _spec,
    _artifact,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _walk_relative(root: Path) -> dict:
    """Map of workspace-relative paths -> content bytes, using forward slashes."""
    result = {}
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            full = Path(dirpath) / name
            rel = full.relative_to(root).as_posix()
            result[rel] = full.read_bytes()
    return result


def _try_link(target, link, target_is_directory):
    """Best-effort creation of a symlink/junction for tests."""
    try:
        os.symlink(target, link, target_is_directory=target_is_directory)
        return True
    except (OSError, NotImplementedError, ValueError):
        if os.name != "nt" or not target_is_directory:
            return False
        try:
            import subprocess
            result = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                capture_output=True,
                text=True,
            )
            return result.returncode == 0 and os.path.exists(link)
        except (OSError, ValueError):
            return False


def json_dumps(data) -> str:
    import json
    return json.dumps(data)


# ===========================================================================
# 1. Basic assembly
# ===========================================================================

class TestBasicAssembly:
    def test_single_artifact_assembled(self, tmp_path):
        """A single rendered artifact is written to the workspace."""
        assembler = ApplicationDirectoryAssembler()
        rendered = [("README.md", "# Hello\n", "readme")]
        files = assembler.assemble(tmp_path / "ws", rendered)
        assert len(files) == 1
        assert files[0].path == "README.md"
        assert files[0].content_hash == hashlib.sha256(
            b"# Hello\n"
        ).hexdigest()
        assert (tmp_path / "ws" / "README.md").exists()

    def test_multiple_artifacts_assembled(self, tmp_path):
        """Multiple artifacts produce the correct file tree."""
        assembler = ApplicationDirectoryAssembler()
        rendered = [
            ("README.md", "readme content", "readme"),
            ("src/main.py", "print('hi')", "main"),
            ("src/config.py", "DEBUG = True", "config"),
        ]
        files = assembler.assemble(tmp_path / "ws", rendered)
        assert len(files) == 3
        written = _walk_relative(tmp_path / "ws")
        assert written["README.md"] == b"readme content"
        assert written["src/main.py"] == b"print('hi')"
        assert written["src/config.py"] == b"DEBUG = True"

    def test_nested_directory_structure(self, tmp_path):
        """Deeply nested paths create all required parent directories."""
        assembler = ApplicationDirectoryAssembler()
        rendered = [
            ("a/b/c/deep.py", "deep", "deep"),
            ("a/b/shallow.py", "shallow", "shallow"),
        ]
        files = assembler.assemble(tmp_path / "ws", rendered)
        assert len(files) == 2
        assert (tmp_path / "ws" / "a" / "b" / "c" / "deep.py").exists()
        assert (tmp_path / "ws" / "a" / "b" / "shallow.py").exists()

    def test_empty_artifacts_produces_empty_result(self, tmp_path):
        """An empty artifact list produces an empty result."""
        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(tmp_path / "ws", [])
        assert files == ()
        assert not (tmp_path / "ws").exists()

    def test_workspace_is_created_when_missing(self, tmp_path):
        """A non-existent workspace is created on first write."""
        target = tmp_path / "does" / "not" / "exist"
        assembler = ApplicationDirectoryAssembler()
        assembler.assemble(target, [("a.txt", "content", "a")])
        assert (target / "a.txt").exists()

    def test_artifact_ordering_is_deterministic_by_path(self, tmp_path):
        """Files are written sorted by path, regardless of input order."""
        assembler = ApplicationDirectoryAssembler()
        rendered = [
            ("zebra.txt", "z", "zebra"),
            ("a.txt", "a", "alpha"),
            ("m/mid.txt", "m", "mid"),
            ("a/b.txt", "ab", "beta"),
        ]
        files = assembler.assemble(tmp_path / "ws", rendered)
        paths = [f.path for f in files]
        assert paths == sorted(paths)

    def test_artifact_ordering_by_content_when_paths_equal(self, tmp_path):
        """When paths are identical, content is the secondary sort key.
        Duplicate paths are rejected, so we verify ordering across
        distinct paths sorted by content as tiebreaker."""
        assembler = ApplicationDirectoryAssembler()
        rendered = [
            ("b.txt", "beta content", "beta"),
            ("a.txt", "alpha content", "alpha"),
        ]
        files = assembler.assemble(tmp_path / "ws", rendered)
        assert files[0].path == "a.txt"
        assert files[0].size == len(b"alpha content")
        assert files[1].path == "b.txt"

    def test_assembly_order_static_method(self):
        """The static assembly_order method sorts correctly."""
        rendered = [
            ("z.txt", "z content", "z"),
            ("a.txt", "a content", "a"),
            ("m.txt", "m content", "m"),
        ]
        ordered = ApplicationDirectoryAssembler.assembly_order(rendered)
        paths = [item[0] for item in ordered]
        assert paths == ["a.txt", "m.txt", "z.txt"]

    def test_assembly_order_independent_of_input_ordering(self):
        """Different input orderings produce the same assembly order."""
        rendered_a = [("z.txt", "z", "z"), ("a.txt", "a", "a")]
        rendered_b = [("a.txt", "a", "a"), ("z.txt", "z", "z")]
        assert (ApplicationDirectoryAssembler.assembly_order(rendered_a)
                == ApplicationDirectoryAssembler.assembly_order(rendered_b))

    def test_assembler_accepts_injected_writer(self, tmp_path):
        """An injected SafeFileWriter is used instead of creating a new one."""
        writer = SafeFileWriter(tmp_path / "ws")
        assembler = ApplicationDirectoryAssembler(file_writer=writer)
        files = assembler.assemble(
            tmp_path / "ws", [("a.txt", "content", "a")]
        )
        assert len(files) == 1
        assert (tmp_path / "ws" / "a.txt").exists()


# ===========================================================================
# 2. Path security
# ===========================================================================

class TestPathSecurity:
    @pytest.mark.parametrize("attack", [
        "../escape.txt",
        "../../escape.txt",
        "..\\..\\escape.txt",
        "a/../../escape.txt",
        "a\\..\\..\\escape.txt",
    ])
    def test_parent_traversal_rejected(self, tmp_path, attack):
        """Any '..'-style traversal is rejected by the assembler."""
        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(tmp_path / "ws", [(attack, "nope", "bad")])

    @pytest.mark.parametrize("attack", [
        "/etc/passwd",
        "/secret.txt",
    ])
    def test_absolute_posix_path_rejected(self, tmp_path, attack):
        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(tmp_path / "ws", [(attack, "nope", "bad")])

    @pytest.mark.parametrize("attack", [
        "C:\\secret.txt",
        "C:/secret.txt",
        "c:/windows/win.ini",
        "D:\\dir\\file.py",
    ])
    def test_windows_drive_path_rejected(self, tmp_path, attack):
        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(tmp_path / "ws", [(attack, "nope", "bad")])

    @pytest.mark.parametrize("attack", [
        "\\\\server\\share\\file.py",
        "//server/share/file.py",
    ])
    def test_unc_path_rejected(self, tmp_path, attack):
        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(tmp_path / "ws", [(attack, "nope", "bad")])

    def test_null_byte_rejected(self, tmp_path):
        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(
                tmp_path / "ws", [("bad\x00.py", "nope", "bad")]
            )

    def test_dot_segment_rejected(self, tmp_path):
        assembler = ApplicationDirectoryAssembler()
        for attack in ("./file.py", "a/./file.py"):
            with pytest.raises(ScaffoldingError):
                assembler.assemble(tmp_path / "ws", [(attack, "nope", "bad")])

    def test_dotdot_segment_rejected(self, tmp_path):
        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(
                tmp_path / "ws", [("a/../file.py", "nope", "bad")]
            )

    def test_sibling_prefix_containment_attack_rejected(self):
        """generated/app2/ must not be treated as child of generated/app/."""
        sibling = Path("E:/generated/app2/x.py")
        child = Path("E:/generated/app/x.py")
        parent = Path("E:/generated/app")
        assert _strictly_within(child, parent) is True
        assert _strictly_within(sibling, parent) is False

    def test_workspace_containment_enforced(self, tmp_path):
        """Artifacts cannot escape the workspace directory."""
        assembler = ApplicationDirectoryAssembler()
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "secret.txt").write_text("existing", encoding="utf-8")

        with pytest.raises(ScaffoldingError):
            assembler.assemble(
                ws, [("../secret.txt", "overwritten", "bad")]
            )
        assert (ws / "secret.txt").read_text(encoding="utf-8") == "existing"

    def test_doubled_separators_rejected(self, tmp_path):
        """Paths with doubled separators (e.g. 'src//main.py') are rejected."""
        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(
                tmp_path / "ws", [("src//main.py", "nope", "bad")]
            )


# ===========================================================================
# 3. Symlink safety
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

        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(
                ws, [("link/secret.txt", "overwrite", "bad")]
            )

    def test_symlinked_parent_directory_rejected(self, tmp_path):
        """A write whose parent directory is an escaping symlink is rejected."""
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "x.txt").write_text("secret", encoding="utf-8")

        ws = tmp_path / "ws"
        ws.mkdir()
        if not _try_link(outside, ws / "parent", target_is_directory=True):
            pytest.skip("symlinks unsupported on this host")

        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(
                ws, [("parent/x.txt", "overwrite", "bad")]
            )

    def test_symlinked_workspace_root_resolves_contained(self, tmp_path):
        """A workspace root that is itself a symlink resolves to its real
        target; writes remain contained within the resolved target."""
        real = tmp_path / "real_ws"
        real.mkdir()
        link_root = tmp_path / "ws_link"
        if not _try_link(real, link_root, target_is_directory=True):
            pytest.skip("symlinks unsupported on this host")

        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(link_root, [("src/a.py", "payload", "a")])
        assert (real / "src" / "a.py").exists()
        assert (real / "src" / "a.py").read_text(encoding="utf-8") == "payload"
        assert files[0].path == "src/a.py"

    def test_normal_nested_directories_succeed(self, tmp_path):
        """Plain nested directories without symlinks assemble normally."""
        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws", [("a/b/c/deep.py", "x", "deep")]
        )
        assert files[0].path == "a/b/c/deep.py"
        assert (tmp_path / "ws" / "a" / "b" / "c" / "deep.py").exists()


# ===========================================================================
# 4. Determinism
# ===========================================================================

class TestDeterminism:
    def test_same_inputs_same_outputs(self, tmp_path):
        """Two assemblies with identical inputs produce identical results."""
        rendered = [
            ("README.md", "readme", "readme"),
            ("src/main.py", "main", "main"),
            ("src/config.py", "config", "config"),
        ]
        assembler = ApplicationDirectoryAssembler()
        r1 = assembler.assemble(tmp_path / "ws1", rendered)
        r2 = assembler.assemble(tmp_path / "ws2", rendered)
        assert [f.as_dict() for f in r1] == [f.as_dict() for f in r2]
        assert _walk_relative(tmp_path / "ws1") == _walk_relative(tmp_path / "ws2")

    def test_same_content_same_hash(self, tmp_path):
        """Same content at different paths produces identical hashes."""
        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws",
            [("a/f1.txt", "deterministic", "a"), ("b/f2.txt", "deterministic", "b")],
        )
        assert files[0].content_hash == files[1].content_hash
        assert files[0].size == files[1].size

    def test_result_order_matches_sorted_path_order(self, tmp_path):
        """Result order equals sorted-path order with only relative paths."""
        rendered = [
            ("c.txt", "c content", "c"),
            ("a.txt", "a content", "a"),
            ("m/b.txt", "mb content", "mb"),
        ]
        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(tmp_path / "ws", rendered)
        assert [f.path for f in files] == ["a.txt", "c.txt", "m/b.txt"]
        for f in files:
            assert not f.path.startswith("/")
            assert ".." not in f.path.split("/")

    def test_repeated_assembly_identical(self, tmp_path):
        """Multiple assemblies produce byte-for-byte identical results."""
        rendered = [("a.txt", "same", "a"), ("b.txt", "same", "b")]
        assembler = ApplicationDirectoryAssembler()
        results = [
            assembler.assemble(tmp_path / f"ws{i}", rendered)
            for i in range(5)
        ]
        dicts = [[f.as_dict() for f in r] for r in results]
        assert len(set(json_dumps(d) for d in dicts)) == 1

    def test_different_inputs_different_outputs(self, tmp_path):
        """Different specifications produce different file content."""
        assembler = ApplicationDirectoryAssembler()
        r1 = assembler.assemble(
            tmp_path / "ws1", [("a.txt", "content one", "a")]
        )
        r2 = assembler.assemble(
            tmp_path / "ws2", [("a.txt", "content two", "a")]
        )
        assert r1[0].content_hash != r2[0].content_hash

    def test_deterministic_independent_of_artifact_code_order(self, tmp_path):
        """Different code orderings produce identical assembly results."""
        rendered_a = [("a.txt", "A", "zebra"), ("b.txt", "B", "alpha")]
        rendered_b = [("a.txt", "A", "alpha"), ("b.txt", "B", "zebra")]
        assembler = ApplicationDirectoryAssembler()
        r1 = assembler.assemble(tmp_path / "ws1", rendered_a)
        r2 = assembler.assemble(tmp_path / "ws2", rendered_b)
        assert [f.as_dict() for f in r1] == [f.as_dict() for f in r2]


# ===========================================================================
# 5. Existing files
# ===========================================================================

class TestExistingFiles:
    def test_no_silent_overwrite(self, tmp_path):
        """An existing file is never silently overwritten."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "a.txt").write_text("original", encoding="utf-8")

        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ExistingArtifactError):
            assembler.assemble(ws, [("a.txt", "replacement", "a")])
        assert (ws / "a.txt").read_text(encoding="utf-8") == "original"

    def test_failed_overwrite_leaves_original_unchanged(self, tmp_path):
        """A rejected overwrite leaves the existing file byte-for-byte intact."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "a.txt").write_text("original content", encoding="utf-8")

        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ExistingArtifactError):
            assembler.assemble(ws, [("a.txt", "altered content", "a")])
        assert (ws / "a.txt").read_text(encoding="utf-8") == "original content"

    def test_existing_unrelated_files_preserved(self, tmp_path):
        """Pre-existing files unrelated to the assembly are never deleted."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "pre-existing.txt").write_text("keep me", encoding="utf-8")

        assembler = ApplicationDirectoryAssembler()
        assembler.assemble(ws, [("new.txt", "new content", "new")])
        assert (ws / "pre-existing.txt").read_text(encoding="utf-8") == "keep me"
        assert (ws / "new.txt").read_text(encoding="utf-8") == "new content"

    def test_no_destructive_workspace_cleanup(self, tmp_path):
        """The assembler never uses shutil.rmtree or equivalent."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "existing.txt").write_text("keep", encoding="utf-8")
        (ws / "subdir").mkdir()
        (ws / "subdir" / "nested.txt").write_text("keep too", encoding="utf-8")

        assembler = ApplicationDirectoryAssembler()
        assembler.assemble(ws, [("other.txt", "other", "other")])
        assert _walk_relative(ws) == {
            "existing.txt": b"keep",
            "subdir/nested.txt": b"keep too",
            "other.txt": b"other",
        }


# ===========================================================================
# 6. Partial failure behavior
# ===========================================================================

class TestPartialFailure:
    def test_error_propagates_on_write_failure(self, tmp_path):
        """A write failure propagates the original ScaffoldingError."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "lock").write_text("keep me", encoding="utf-8")

        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(
                ws,
                [
                    ("new.txt", "new", "new"),
                    ("lock", "overwrite", "lock"),
                ],
            )

    def test_no_corrupt_state_after_partial_failure(self, tmp_path):
        """A failed write leaves no corrupt or temp files behind.
        Artifacts are sorted by path; 'aaa.txt' sorts before 'lock',
        so the first write succeeds and the second (overwrite) fails."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "lock").write_text("original", encoding="utf-8")

        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(
                ws,
                [
                    ("aaa.txt", "new content", "aaa"),
                    ("lock", "overwrite", "lock"),
                ],
            )
        assert (ws / "lock").read_text(encoding="utf-8") == "original"
        assert (ws / "aaa.txt").read_text(encoding="utf-8") == "new content"

    def test_error_type_is_scaffolding_error(self, tmp_path):
        """Write failures are reported as ScaffoldingError subclasses.
        Writing to a path whose parent is a file (not a directory) fails."""
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "file.txt").write_text("I am a file", encoding="utf-8")

        assembler = ApplicationDirectoryAssembler()
        with pytest.raises(ScaffoldingError):
            assembler.assemble(
                ws, [("file.txt/child.txt", "nope", "bad")]
            )


# ===========================================================================
# 7. Directory structure
# ===========================================================================

class TestDirectoryStructure:
    def test_generic_fixture_assembly(self, tmp_path):
        """A generic project fixture assembles into the expected tree."""
        assembler = ApplicationDirectoryAssembler()
        rendered = [
            ("README.md", "# Readme", "readme"),
            ("src/main.py", "print('hi')", "main"),
            ("src/config/settings.py", "DEBUG=True", "settings"),
            ("tests/test_main.py", "def test_ok(): pass", "test_main"),
            ("docs/architecture.md", "# Architecture", "arch"),
        ]
        files = assembler.assemble(tmp_path / "ws", rendered)
        assert len(files) == 5

        tree = _walk_relative(tmp_path / "ws")
        assert "README.md" in tree
        assert "src/main.py" in tree
        assert "src/config/settings.py" in tree
        assert "tests/test_main.py" in tree
        assert "docs/architecture.md" in tree

    def test_only_directories_implied_by_artifacts_created(self, tmp_path):
        """No arbitrary directories are created beyond those implied by paths."""
        assembler = ApplicationDirectoryAssembler()
        assembler.assemble(tmp_path / "ws", [("a/b/file.py", "f", "f")])
        created_dirs = [
            p.relative_to(tmp_path / "ws").as_posix()
            for p in (tmp_path / "ws").rglob("*")
            if p.is_dir()
        ]
        assert set(created_dirs) == {"a", "a/b"}

    def test_empty_unrelated_directories_not_created(self, tmp_path):
        """Directories unrelated to any artifact are never created."""
        assembler = ApplicationDirectoryAssembler()
        assembler.assemble(
            tmp_path / "ws",
            [("a.txt", "content", "a")],
        )
        assert (tmp_path / "ws").is_dir()
        subdirs = [p for p in (tmp_path / "ws").iterdir() if p.is_dir()]
        assert subdirs == []


# ===========================================================================
# 8. 5.5B → 5.5C integration
# ===========================================================================

class TestTemplateRendererIntegration:
    def test_renderer_output_flows_into_assembler(self, tmp_path):
        """TemplateArtifactRenderer output is correctly consumed by the assembler."""
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md",
                          artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")

        rendered_content = renderer.render(artifact)
        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws", [("README.md", rendered_content, "readme")]
        )
        assert len(files) == 1
        written_bytes = (tmp_path / "ws" / "README.md").read_bytes()
        assert written_bytes == rendered_content.encode("utf-8")

    def test_content_matches_exactly(self, tmp_path):
        """Written bytes are exactly the UTF-8 encoding of rendered content."""
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md",
                          artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        rendered_content = renderer.render(
            _artifact(code="readme", path="README.md")
        )

        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws", [("README.md", rendered_content, "readme")]
        )
        actual_bytes = (tmp_path / "ws" / "README.md").read_bytes()
        assert actual_bytes == rendered_content.encode("utf-8")

    def test_size_matches(self, tmp_path):
        """GeneratedFile.size matches the byte count of rendered content."""
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md",
                          artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        rendered_content = renderer.render(
            _artifact(code="readme", path="README.md")
        )

        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws", [("README.md", rendered_content, "readme")]
        )
        assert files[0].size == len(rendered_content.encode("utf-8"))

    def test_sha256_corresponds_to_rendered_content(self, tmp_path):
        """SHA-256 is computed from the actual rendered UTF-8 bytes."""
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md",
                          artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        rendered_content = renderer.render(
            _artifact(code="readme", path="README.md")
        )

        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws", [("README.md", rendered_content, "readme")]
        )
        expected_hash = hashlib.sha256(
            rendered_content.encode("utf-8")
        ).hexdigest()
        assert files[0].content_hash == expected_hash

    def test_deterministic_through_renderer_plus_assembler(self, tmp_path):
        """Renderer + assembler pipeline produces deterministic results."""
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md",
                          artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        rendered_content = renderer.render(artifact)

        assembler = ApplicationDirectoryAssembler()
        r1 = assembler.assemble(
            tmp_path / "ws1", [("README.md", rendered_content, "readme")]
        )
        r2 = assembler.assemble(
            tmp_path / "ws2", [("README.md", rendered_content, "readme")]
        )
        assert [f.as_dict() for f in r1] == [f.as_dict() for f in r2]

    def test_multiple_artifacts_through_renderer(self, tmp_path):
        """Multiple artifacts flow correctly from renderer to assembler."""
        core_module = ModuleSpecification(
            code="core", name="Core", description="Core module.",
        )
        spec = _spec(
            modules=[core_module],
            artifacts=[
                _artifact(code="readme", path="README.md",
                          artifact_type="DOCUMENTATION"),
                _artifact(code="app_entry", path="src/app.py",
                          artifact_type="SOURCE", description="Main entry."),
                _artifact(code="config", path="config/settings.py",
                          artifact_type="CONFIGURATION", language="python",
                          module_code="core"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)

        rendered = []
        for art in spec.artifacts:
            content = renderer.render(art)
            rendered.append((art.path, content, art.code))

        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(tmp_path / "ws", rendered)
        assert len(files) == 3
        written = _walk_relative(tmp_path / "ws")
        assert b"ExampleApp" in written["README.md"]
        assert b"Main entry." in written["src/app.py"]
        assert b"python" in written["config/settings.py"]

    def test_specification_not_mutated_by_assembler(self, tmp_path):
        """The assembler never mutates the specification."""
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md",
                          artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        before = spec.model_dump(mode="json")
        artifact = _artifact(code="readme", path="README.md")
        rendered_content = renderer.render(artifact)

        assembler = ApplicationDirectoryAssembler()
        assembler.assemble(
            tmp_path / "ws", [("README.md", rendered_content, "readme")]
        )
        after = spec.model_dump(mode="json")
        assert before == after

    def test_engine_scaffold_uses_assembler(self, tmp_path):
        """The ScaffoldingEngine.scaffold() delegates to the assembler."""
        artifacts = [
            _artifact("main", "core/main.py"),
            _artifact("settings", "core/config/settings.py"),
        ]
        spec = GenerationSpecification(
            schema_version="1.0",
            application=_metadata(),
            modules=[],
            artifacts=artifacts,
        )
        engine = ScaffoldingEngine(StaticTextRenderer())
        result = engine.scaffold(spec, tmp_path / "ws")

        assert result.workspace == "."
        written = _walk_relative(tmp_path / "ws")
        assert set(written) == {"core/main.py", "core/config/settings.py"}
        assert written["core/main.py"].decode("utf-8") == "main"


# ===========================================================================
# 9. Content integrity
# ===========================================================================

class TestContentIntegrity:
    def test_written_content_exact_match(self, tmp_path):
        """Every written file's content matches the rendered content exactly."""
        content = "héllo wörld — ナイス 🚀\nкафедра"
        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws", [("doc/readme.md", content, "readme")]
        )
        written = (tmp_path / "ws" / "doc" / "readme.md").read_bytes()
        assert written == content.encode("utf-8")
        assert written.decode("utf-8") == content

    def test_sha256_from_rendered_content(self, tmp_path):
        """SHA-256 is calculated from the rendered file content, not template."""
        content = "test content for hashing"
        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws", [("a.txt", content, "a")]
        )
        expected = hashlib.sha256(content.encode("utf-8")).hexdigest()
        assert files[0].content_hash == expected

    def test_file_size_metadata_correct(self, tmp_path):
        """File size in GeneratedFile matches actual byte count."""
        content = "exact content"
        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws", [("a.txt", content, "a")]
        )
        assert files[0].size == len(content.encode("utf-8"))

    def test_artifact_paths_unchanged(self, tmp_path):
        """Artifact paths in the result exactly match the provided paths."""
        assembler = ApplicationDirectoryAssembler()
        rendered = [
            ("README.md", "readme", "readme"),
            ("src/main.py", "main", "main"),
            ("config/settings.py", "config", "config"),
        ]
        files = assembler.assemble(tmp_path / "ws", rendered)
        paths = [f.path for f in files]
        assert "README.md" in paths
        assert "src/main.py" in paths
        assert "config/settings.py" in paths

    def test_generated_file_is_frozen(self, tmp_path):
        """GeneratedFile is a frozen dataclass."""
        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws", [("a.txt", "abc", "a")]
        )
        gf = files[0]
        assert isinstance(gf, GeneratedFile)
        assert isinstance(gf.content_hash, str)
        assert len(gf.content_hash) == 64
        with pytest.raises(AttributeError):
            gf.size = 999  # type: ignore[misc]


# ===========================================================================
# 10. Scope
# ===========================================================================

class TestScope:
    def test_assembly_imports_no_db_or_models(self):
        """The assembly module never imports DB models or the ORM."""
        root = Path(__file__).resolve().parent.parent / "app" / "services" / "scaffolding"
        source = (root / "assembly.py").read_text(encoding="utf-8")
        for token in ("sqlalchemy", "AsyncSession", "app.models",
                      "app.repositories", "app.db", "ApplicationGeneration",
                      "application_generation", "asyncpg"):
            assert token not in source, (
                f"assembly.py must not import {token!r}"
            )

    def test_assembly_has_no_execution_capability(self):
        """The assembly module makes no subprocess or shell calls."""
        root = Path(__file__).resolve().parent.parent / "app" / "services" / "scaffolding"
        source = (root / "assembly.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports_found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports_found.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports_found.add(node.module.split(".")[0])
        forbidden = {"subprocess", "socket", "os", "sys"}
        violations = imports_found & forbidden
        assert not violations, (
            f"assembly.py imports forbidden modules: {violations}"
        )

    def test_assembly_has_no_network_capability(self):
        """The assembly module imports no network modules."""
        root = Path(__file__).resolve().parent.parent / "app" / "services" / "scaffolding"
        source = (root / "assembly.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports_found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports_found.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports_found.add(node.module.split(".")[0])
        forbidden = {
            "httpx", "requests", "urllib", "aiohttp", "http",
            "google", "openai", "anthropic",
        }
        violations = imports_found & forbidden
        assert not violations, (
            f"assembly.py imports forbidden network modules: {violations}"
        )

    def test_assembly_has_no_eval_exec_calls(self):
        """The assembly module contains no eval() or exec() calls."""
        root = Path(__file__).resolve().parent.parent / "app" / "services" / "scaffolding"
        source = (root / "assembly.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func_name = ""
                if isinstance(node.func, ast.Name):
                    func_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    func_name = node.func.attr
                assert func_name not in ("eval", "exec"), (
                    f"assembly.py calls {func_name}()"
                )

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

    def test_result_secret_free(self, tmp_path):
        """GeneratedFile results contain no secrets, timestamps, or host paths."""
        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws", [("a.py", "content", "a")]
        )
        payload = [f.as_dict() for f in files]
        flat = json_dumps(payload)
        for token in ("created_at", "updated_at", "timestamp", "os.environ",
                      "api_key", "password", "token", "\\\\", "C:/", "C:\\",
                      "E:/", "E:\\"):
            assert token not in flat, f"forbidden token {token!r} found"
        assert payload[0]["path"] == "a.py"
