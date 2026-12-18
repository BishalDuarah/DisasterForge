"""
Sprint 6.5 — ArtifactContentReader security & correctness tests.

Unit-level, filesystem-only coverage of ``app.services.artifact_content.
ArtifactContentReader`` (no DB, no HTTP, no LLM):

  A.  Happy path: bounded UTF-8 payloads, integrity (size + sha256), logical
      path returned, no mutation.
  B.  Path safety: absolute / drive / UNC / traversal / dot / empty /
      NUL-byte inputs are rejected before touching the disk.
  C.  Symlink & junction safety: escaping junctions, internal junctions, and
      symlinked files are rejected; the workspace is resolved before reading.
  D.  Bounded read: payloads at/under the limit pass, over-limit payloads are
      rejected via the stat pre-check, custom limits are honoured.
  E.  Encoding: strict UTF-8 only; binary / invalid sequences are rejected.
  F.  Error scrubbing: messages never contain physical paths or the
      workspace location.

All fixtures use temporary directories. Nothing is ever written outside the
temporary workspace.
"""
from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path

import pytest

from app.services.artifact_content import (
    ArtifactContentError,
    ArtifactContentNotFoundError,
    ArtifactContentPathError,
    ArtifactContentReader,
    ArtifactContentTooLargeError,
    ArtifactContentUnsupportedError,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

PROJECT_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")
GENERATION_ID = uuid.UUID("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee")


def _make_reader(tmp_path: Path, ws_name: str = "ws") -> ArtifactContentReader:
    return ArtifactContentReader(workspace_root=str(tmp_path / ws_name))


def _workspace(tmp_path: Path, ws_name: str = "ws") -> Path:
    return (
        (tmp_path / ws_name).resolve()
        / f"project-{PROJECT_ID}"
        / f"generation-{GENERATION_ID}"
    )


def _write(tmp_path: Path, rel: str, data: bytes, ws_name: str = "ws") -> Path:
    target = _workspace(tmp_path, ws_name).joinpath(*rel.split("/"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def _try_link(target: Path, link: Path, target_is_directory: bool):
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


# ===========================================================================
# A. Happy path
# ===========================================================================

class TestHappyPath:
    def test_reads_nested_utf8_payload(self, tmp_path):
        content = "def hello():\n    return 'x'\n"
        _write(tmp_path, "core/main.py", content.encode("utf-8"))
        reader = _make_reader(tmp_path)

        result = reader.read(
            project_id=PROJECT_ID,
            generation_id=GENERATION_ID,
            artifact_path="core/main.py",
        )
        assert result.content == content
        assert result.path == "core/main.py"
        assert result.size == len(content.encode("utf-8"))
        assert result.sha256 == hashlib.sha256(content.encode("utf-8")).hexdigest()

    def test_unicode_and_multiline_payload(self, tmp_path):
        content = "héllo wörld — ナイス 🚀\nкафедра\n"
        _write(tmp_path, "docs/readme.md", content.encode("utf-8"))
        result = _make_reader(tmp_path).read(
            project_id=PROJECT_ID,
            generation_id=GENERATION_ID,
            artifact_path="docs/readme.md",
        )
        assert result.content == content
        assert result.size == len(content.encode("utf-8"))

    def test_empty_file_returns_empty_string(self, tmp_path):
        _write(tmp_path, "config/empty", b"")
        result = _make_reader(tmp_path).read(
            project_id=PROJECT_ID,
            generation_id=GENERATION_ID,
            artifact_path="config/empty",
        )
        assert result.content == ""
        assert result.size == 0
        assert result.sha256 == hashlib.sha256(b"").hexdigest()

    def test_backslash_separators_normalized(self, tmp_path):
        content = "x = 1"
        target = _workspace(tmp_path).joinpath("core", "config.py")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))
        result = _make_reader(tmp_path).read(
            project_id=PROJECT_ID,
            generation_id=GENERATION_ID,
            artifact_path="core\\config.py",
        )
        assert result.path == "core/config.py"
        assert result.content == content

    def test_workspace_derivation_matches_convention(self, tmp_path):
        ws = _make_reader(tmp_path).resolve_generation_workspace(
            project_id=PROJECT_ID,
            generation_id=GENERATION_ID,
        )
        assert ws.is_absolute()
        assert ws.name == f"generation-{GENERATION_ID}"
        assert ws.parent.name == f"project-{PROJECT_ID}"

    def test_read_never_mutates_the_payload(self, tmp_path):
        content = "immutable"
        target = _write(tmp_path, "a.txt", content.encode("utf-8"))
        before = target.read_bytes()
        _make_reader(tmp_path).read(
            project_id=PROJECT_ID,
            generation_id=GENERATION_ID,
            artifact_path="a.txt",
        )
        assert target.read_bytes() == before

    def test_missing_file_raises_not_found(self, tmp_path):
        with pytest.raises(ArtifactContentNotFoundError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="no/such/file.py",
            )

    def test_open_directory_raises_unsupported(self, tmp_path):
        (tmp_path / "ws").mkdir(parents=True, exist_ok=True)
        _workspace(tmp_path).joinpath("dir").mkdir(parents=True, exist_ok=True)
        with pytest.raises(ArtifactContentUnsupportedError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="dir",
            )

    def test_other_generation_missing_is_not_found(self, tmp_path):
        """A file that exists under another generation id is not readable."""
        other = GENERATION_ID
        other_gen = uuid.UUID("ffffffff-0000-1111-2222-333333333333")
        other_path = (
            (tmp_path / "ws").resolve()
            / f"project-{PROJECT_ID}"
            / f"generation-{other_gen}"
            / "a.txt"
        )
        other_path.parent.mkdir(parents=True, exist_ok=True)
        other_path.write_bytes(b"other")
        with pytest.raises(ArtifactContentNotFoundError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=other,
                artifact_path="a.txt",
            )


# ===========================================================================
# B. Path safety
# ===========================================================================

class TestPathSafety:
    @pytest.mark.parametrize(
        "bad",
        [
            "/etc/passwd",
            "/absolute/posix",
            "C:/Windows/system32/cmd.exe",
            "C:\\Windows\\system32\\cmd.exe",
            "\\\\server\\share\\file.txt",
            "../secret.txt",
            "core/../../secret.txt",
            "a/./b.txt",
            ".",
            "..",
            "",
            "   ",
            "bad\x00null.py",
            "bad.\\x",
            "core//main.py",
        ],
    )
    def test_unsafe_paths_rejected_before_disk(self, tmp_path, bad):
        with pytest.raises(ArtifactContentPathError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path=bad,
            )

    def test_trailing_slash_unsafe(self, tmp_path):
        with pytest.raises(ArtifactContentPathError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="a/b/..",
            )

    def test_absolute_path_never_reads_host_file(self, tmp_path):
        """Even a real file at an absolute path must not be readable."""
        outside = tmp_path / "outside-secret.txt"
        outside.write_bytes(b"secret")
        with pytest.raises(ArtifactContentPathError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path=str(outside),
            )


# ===========================================================================
# C. Symlink & junction safety
# ===========================================================================

class TestSymlinkSafety:
    def _seed_junction(
        self,
        tmp_path: Path,
        *,
        link_name: str,
        target: Path,
    ) -> Path:
        workspace = _workspace(tmp_path)
        workspace.mkdir(parents=True, exist_ok=True)
        target.mkdir(parents=True, exist_ok=True)
        link = workspace / link_name
        if not _try_link(target, link, target_is_directory=True):
            pytest.skip("symlinks/junctions unsupported on this host")
        return link

    def test_escaping_junction_component_rejected(self, tmp_path):
        outside = tmp_path / "outside"
        outside.mkdir(parents=True, exist_ok=True)
        (outside / "evil.txt").write_bytes(b"secret")
        self._seed_junction(tmp_path, link_name="link", target=outside)
        with pytest.raises(ArtifactContentPathError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="link/evil.txt",
            )

    def test_internal_junction_component_rejected(self, tmp_path):
        """A junction that stays inside the workspace is still refused."""
        workspace = _workspace(tmp_path)
        workspace.mkdir(parents=True, exist_ok=True)
        real = workspace / "real"
        real.mkdir(parents=True, exist_ok=True)
        (real / "x.txt").write_bytes(b"inside")
        link = workspace / "alias"
        if not _try_link(real, link, target_is_directory=True):
            pytest.skip("symlinks/junctions unsupported on this host")
        with pytest.raises(ArtifactContentPathError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="alias/x.txt",
            )

    def test_symlinked_file_rejected(self, tmp_path):
        outside = tmp_path / "outside-file.txt"
        outside.write_bytes(b"secret")
        workspace = _workspace(tmp_path)
        workspace.mkdir(parents=True, exist_ok=True)
        link = workspace / "file.py"
        if not _try_link(outside, link, target_is_directory=False):
            pytest.skip("file symlinks unsupported on this host")
        with pytest.raises(ArtifactContentPathError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="file.py",
            )


# ===========================================================================
# D. Bounded read
# ===========================================================================

class TestBoundedRead:
    def test_payload_exactly_at_limit_accepted(self, tmp_path):
        content = "e" * 262144
        _write(tmp_path, "big.txt", content.encode("utf-8"))
        result = _make_reader(tmp_path).read(
            project_id=PROJECT_ID,
            generation_id=GENERATION_ID,
            artifact_path="big.txt",
        )
        assert result.size == 262144
        assert result.content == content

    def test_payload_just_over_limit_rejected(self, tmp_path):
        _write(tmp_path, "big.txt", b"e" * 262145)
        with pytest.raises(ArtifactContentTooLargeError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="big.txt",
            )

    def test_custom_limit_honoured(self, tmp_path):
        _write(tmp_path, "file.txt", b"1234567890")
        reader = _make_reader(tmp_path)
        assert (
            reader.read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="file.txt",
                max_bytes=10,
            ).content
            == "1234567890"
        )
        with pytest.raises(ArtifactContentTooLargeError):
            reader.read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="file.txt",
                max_bytes=9,
            )

    def test_non_positive_limit_rejected(self, tmp_path):
        _write(tmp_path, "file.txt", b"x")
        with pytest.raises(ArtifactContentTooLargeError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="file.txt",
                max_bytes=0,
            )


# ===========================================================================
# E. Encoding
# ===========================================================================

class TestEncoding:
    def test_valid_utf8_accepted(self, tmp_path):
        content = "héllo — ナイス 🚀"
        _write(tmp_path, "a.txt", content.encode("utf-8"))
        assert (
            _make_reader(tmp_path)
            .read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="a.txt",
            )
            .content
            == content
        )

    def test_invalid_utf8_rejected(self, tmp_path):
        _write(tmp_path, "a.txt", b"\xff\xfe\x00bad")
        with pytest.raises(ArtifactContentUnsupportedError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="a.txt",
            )

    def test_binary_payload_rejected(self, tmp_path):
        _write(tmp_path, "blob.bin", bytes(range(256)))
        with pytest.raises(ArtifactContentUnsupportedError):
            _make_reader(tmp_path).read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="blob.bin",
            )


# ===========================================================================
# F. Error scrubbing (no physical paths in messages)
# ===========================================================================

class TestErrorScrubbing:
    def test_messages_never_mention_physical_locations(self, tmp_path):
        reader = _make_reader(tmp_path)

        def _message(fn) -> str:
            try:
                fn()
            except ArtifactContentError as exc:
                return str(exc)
            raise AssertionError("expected an ArtifactContentError")

        missing = _message(
            lambda: reader.read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="gone.py",
            )
        )
        unsafe = _message(
            lambda: reader.read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="../escape.py",
            )
        )
        _write(tmp_path, "huge.bin", b"e" * 262145)
        oversized = _message(
            lambda: reader.read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="huge.bin",
            )
        )
        _write(tmp_path, "bin.bin", b"\xff\x00\x01")
        binary = _message(
            lambda: reader.read(
                project_id=PROJECT_ID,
                generation_id=GENERATION_ID,
                artifact_path="bin.bin",
            )
        )

        for message in (missing, unsafe, oversized, binary):
            assert "tmp" not in message
            assert "ws" not in message.casefold()
            assert "project-" not in message
            assert "generation-" not in message
            assert str(tmp_path) not in message