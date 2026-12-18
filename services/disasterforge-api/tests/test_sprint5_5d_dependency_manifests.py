"""
Sprint 5.5D — Dependency & Manifest Generation Test Suite.

Tests the deterministic translation of ``GenerationSpecification`` external
dependencies into declarative manifest artifacts, and the integration with the
5.5C assembly boundary.

Covers:

    1.  Basic pypi generation (single/multiple/versioned/unversioned deps)
    2.  Node.js (package.json) generation (canonical JSON, order, scoped names)
    3.  Determinism (same input → same bytes/SHA-256, ordering, newlines)
    4.  Validation (duplicates, conflicts, missing names, invalid structure,
        missing/malformed manifest config, unsupported ecosystem)
    5.  Empty dependency behavior (contract-driven, nothing invented)
    6.  Security (shell metacharacters, command substitution, backticks, path
        traversal, malicious specifiers; dependency strings treated as data)
    7.  Integration with 5.5C (assembler, SafeFileWriter, collisions before
        writes, SHA-256 reflects content)
    8.  Immutability (specification & profile configuration never mutated)
    9.  Scope (no execution/network/db capability in manifest sources,
        alembic head unchanged, no migrations)
"""
import ast
import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest

from app.schemas.generation_specification import (
    ApplicationMetadata,
    ArtifactSpecification,
    ExternalPackageDependency,
    GenerationSpecification,
)
from app.services.scaffolding import (
    ApplicationDirectoryAssembler,
    ConflictingDependencySpecificationError,
    DependencyEcosystemMismatchError,
    DependencyManifestError,
    DependencyManifestGenerator,
    DuplicateArtifactPathError,
    ManifestArtifact,
    ManifestConfigurationError,
    NpmPackageManifestGenerator,
    PythonRequirementsManifestGenerator,
    SafeFileWriter,
    ScaffoldingEngine,
    ScaffoldingError,
    ScaffoldingSpecificationError,
    StaticTextRenderer,
    UnsupportedDependencyEcosystemError,
    UnsupportedDependencySpecificationError,
    UnsafeDependencyValueError,
    generate_manifests,
)
from app.services.scaffolding.filesystem import GeneratedFile

PYPI_PROFILE: Dict[str, Any] = {
    "manifest": {"ecosystem": "pypi", "path": "requirements.txt"}
}
NPM_PROFILE: Dict[str, Any] = {
    "manifest": {"ecosystem": "npm", "path": "package.json"}
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _metadata(code: str = "example-app") -> ApplicationMetadata:
    return ApplicationMetadata(
        name="ExampleApp",
        description="A deterministic test application.",
        code=code,
        version="1.0",
    )


def _dep(
    name: str,
    version_constraint: Optional[str] = None,
    ecosystem: Optional[str] = None,
    description: Optional[str] = None,
) -> ExternalPackageDependency:
    return ExternalPackageDependency(
        name=name,
        version_constraint=version_constraint,
        ecosystem=ecosystem,
        description=description,
    )


def _artifact(
    code: str = "readme",
    path: str = "README.md",
    artifact_type: str = "DOCUMENTATION",
) -> ArtifactSpecification:
    return ArtifactSpecification(
        code=code,
        path=path,
        artifact_type=artifact_type,
    )


def _spec(
    external_dependencies: Optional[List[ExternalPackageDependency]] = None,
    artifacts: Optional[List[ArtifactSpecification]] = None,
    code: str = "example-app",
) -> GenerationSpecification:
    return GenerationSpecification(
        schema_version="1.0",
        application=_metadata(code),
        modules=[],
        artifacts=artifacts or [],
        external_dependencies=external_dependencies or [],
    )


def _sha256(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


# ===========================================================================
# 1. Basic pypi (requirements.txt) generation
# ===========================================================================

class TestPythonRequirementsGeneration:
    def test_single_dependency(self):
        spec = _spec(external_dependencies=[_dep("fastapi", "==0.116.1", "pypi")])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert len(manifests) == 1
        manifest = manifests[0]
        assert manifest.path == "requirements.txt"
        assert manifest.content == "fastapi==0.116.1\n"

    def test_multiple_dependencies_deterministic_order(self):
        spec = _spec(external_dependencies=[
            _dep("pydantic", ">=2.0", "pypi"),
            _dep("httpx", ecosystem="pypi"),
            _dep("fastapi", "==0.116.1", "pypi"),
        ])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert manifests[0].content == (
            "fastapi==0.116.1\nhttpx\npydantic>=2.0\n"
        )

    def test_unversioned_dependency_emitted_without_invented_version(self):
        spec = _spec(external_dependencies=[_dep("httpx", ecosystem="pypi")])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert manifests[0].content == "httpx\n"

    def test_versioned_dependency_emitted_exactly(self):
        spec = _spec(external_dependencies=[
            _dep("pydantic", ">=2.0", "pypi"),
        ])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert manifests[0].content == "pydantic>=2.0\n"

    def test_constraint_without_operator_preserved_verbatim(self):
        spec = _spec(external_dependencies=[_dep("requests", "2.32.0", "pypi")])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert manifests[0].content == "requests2.32.0\n"

    def test_optional_description_is_inert_metadata(self):
        spec = _spec(external_dependencies=[
            _dep("fastapi", "==0.116.1", "pypi", description="Web framework."),
        ])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert manifests[0].content == "fastapi==0.116.1\n"

    def test_generator_reports_deterministic_code_and_path(self):
        spec = _spec(external_dependencies=[_dep("httpx", ecosystem="pypi")])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert manifests[0].code == "manifest-pypi-requirements.txt"

    def test_dependency_without_explicit_ecosystem_is_assumed(self):
        spec = _spec(external_dependencies=[_dep("httpx")])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert manifests[0].content == "httpx\n"


# ===========================================================================
# 2. Node.js (package.json) generation
# ===========================================================================

class TestNodePackageJsonGeneration:
    def test_single_dependency_canonical_json(self):
        spec = _spec(external_dependencies=[_dep("react", "^19.0.0", "npm")])
        manifests = generate_manifests(spec, NPM_PROFILE)
        assert len(manifests) == 1
        manifest = manifests[0]
        assert manifest.path == "package.json"
        assert manifest.content == (
            '{\n  "name": "example-app",\n  "private": true,\n'
            '  "dependencies": {\n    "react": "^19.0.0"\n  }\n}\n'
        )

    def test_dependencies_sorted_in_json(self):
        spec = _spec(external_dependencies=[
            _dep("react", "^19.0.0", "npm"),
            _dep("lodash", "^4.17.0", "npm"),
            _dep("express", "^4.18.0", "npm"),
        ])
        manifests = generate_manifests(spec, NPM_PROFILE)
        payload = json.loads(manifests[0].content)
        assert list(payload["dependencies"].keys()) == [
            "express", "lodash", "react",
        ]
        assert manifests[0].content == (
            '{\n  "name": "example-app",\n  "private": true,\n'
            '  "dependencies": {\n'
            '    "express": "^4.18.0",\n'
            '    "lodash": "^4.17.0",\n'
            '    "react": "^19.0.0"\n'
            '  }\n}\n'
        )

    def test_scoped_package_names_allowed(self):
        spec = _spec(external_dependencies=[_dep("@babel/core", "^7.0.0", "npm")])
        manifests = generate_manifests(spec, NPM_PROFILE)
        payload = json.loads(manifests[0].content)
        assert payload["dependencies"] == {"@babel/core": "^7.0.0"}

    def test_package_name_comes_from_application_code(self):
        spec = _spec(
            code="incident-management",
            external_dependencies=[_dep("react", "^19.0.0", "npm")],
        )
        manifests = generate_manifests(spec, NPM_PROFILE)
        payload = json.loads(manifests[0].content)
        assert payload["name"] == "incident-management"
        assert payload["private"] is True

    def test_private_flag_always_true(self):
        spec = _spec(external_dependencies=[])
        manifests = generate_manifests(spec, NPM_PROFILE)
        payload = json.loads(manifests[0].content)
        assert payload["private"] is True

    def test_unversioned_npm_dependency_rejected_explicitly(self):
        spec = _spec(external_dependencies=[_dep("react", ecosystem="npm")])
        with pytest.raises(UnsupportedDependencySpecificationError):
            generate_manifests(spec, NPM_PROFILE)

    def test_unicode_range_serialization_utf8(self):
        spec = _spec(external_dependencies=[_dep("legacy-pkg", "~2.0.0", "npm")])
        manifests = generate_manifests(spec, NPM_PROFILE)
        assert manifests[0].content.endswith("\n")


# ===========================================================================
# 3. Determinism
# ===========================================================================

class TestDeterminism:
    def _pypi_spec(self):
        return _spec(external_dependencies=[
            _dep("boto3", "==1.34.0", "pypi"),
            _dep("fastapi", ">=0.100", "pypi"),
            _dep("uvicorn", ecosystem="pypi"),
        ])

    def test_same_input_same_output(self):
        spec = self._pypi_spec()
        first = generate_manifests(spec, PYPI_PROFILE)
        second = generate_manifests(spec, PYPI_PROFILE)
        assert first == second
        assert first[0].content == second[0].content
        assert _sha256(first[0].content) == _sha256(second[0].content)

    def test_repeated_generation_identical_bytes(self):
        spec = self._pypi_spec()
        contents = {
            generate_manifests(spec, PYPI_PROFILE)[0].content for _ in range(5)
        }
        assert len(contents) == 1

    def test_input_order_does_not_matter(self):
        deps = [
            _dep("boto3", "==1.34.0", "pypi"),
            _dep("fastapi", ">=0.100", "pypi"),
            _dep("uvicorn", ecosystem="pypi"),
        ]
        spec_a = _spec(external_dependencies=list(deps))
        spec_b = _spec(external_dependencies=list(reversed(deps)))
        assert (
            generate_manifests(spec_a, PYPI_PROFILE)[0].content
            == generate_manifests(spec_b, PYPI_PROFILE)[0].content
        )

    def test_no_timestamps_or_random_values(self):
        spec = self._pypi_spec()
        content = generate_manifests(spec, PYPI_PROFILE)[0].content
        for token in ("2021", "2024", "timestamp", "uuid", "random"):
            assert token not in content, f"forbidden token {token!r}"

    def test_single_newline_terminator_policy(self):
        spec = self._pypi_spec()
        content = generate_manifests(spec, PYPI_PROFILE)[0].content
        assert "\n\n" not in content
        assert content.endswith("\n")

    def test_node_json_deterministic_bytes(self):
        spec = _spec(external_dependencies=[
            _dep("react", "^19.0.0", "npm"),
            _dep("lodash", "^4.17.0", "npm"),
        ])
        a = generate_manifests(spec, NPM_PROFILE)[0].content
        b = generate_manifests(spec, NPM_PROFILE)[0].content
        assert a == b
        assert _sha256(a) == _sha256(b)


# ===========================================================================
# 4. Validation
# ===========================================================================

class TestDuplicateAndConflictHandling:
    def test_identical_duplicates_collapse(self):
        spec = _spec(external_dependencies=[
            _dep("requests", "==2.32.0", "pypi"),
            _dep("requests", "==2.32.0", "pypi"),
        ])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert manifests[0].content == "requests==2.32.0\n"

    def test_identical_duplicates_collapse_in_json(self):
        spec = _spec(external_dependencies=[
            _dep("react", "^19.0.0", "npm"),
            _dep("react", "^19.0.0", "npm"),
        ])
        manifests = generate_manifests(spec, NPM_PROFILE)
        payload = json.loads(manifests[0].content)
        assert payload["dependencies"] == {"react": "^19.0.0"}

    def test_conflicting_duplicate_raises(self):
        spec = _spec(external_dependencies=[
            _dep("requests", "==2.31.0", "pypi"),
            _dep("requests", "==2.32.0", "pypi"),
        ])
        with pytest.raises(ConflictingDependencySpecificationError):
            generate_manifests(spec, PYPI_PROFILE)

    def test_conflicting_duplicate_raises_in_json(self):
        spec = _spec(external_dependencies=[
            _dep("react", "^19.0.0", "npm"),
            _dep("react", "^18.0.0", "npm"),
        ])
        with pytest.raises(ConflictingDependencySpecificationError):
            generate_manifests(spec, NPM_PROFILE)

    def test_duplicate_error_derives_from_scaffolding_hierarchy(self):
        spec = _spec(external_dependencies=[
            _dep("requests", "==2.31.0", "pypi"),
            _dep("requests", "==2.32.0", "pypi"),
        ])
        with pytest.raises(DependencyManifestError):
            generate_manifests(spec, PYPI_PROFILE)
        with pytest.raises(ScaffoldingError):
            generate_manifests(spec, PYPI_PROFILE)


class TestDependencyValidation:
    def test_missing_dependency_name_rejected_at_schema_layer(self):
        with pytest.raises(ValueError):
            ExternalPackageDependency(name="   ", ecosystem="pypi")

    def test_missing_dependency_name_rejected_by_generator(self):
        dep = _dep("fastapi", ecosystem="pypi")
        dep.name = ""
        spec = _spec(external_dependencies=[dep])
        with pytest.raises(UnsafeDependencyValueError):
            PythonRequirementsManifestGenerator().generate(spec, PYPI_PROFILE)

    def test_invalid_dependency_structure_rejected(self):
        spec = _spec(external_dependencies=[])
        spec.external_dependencies = [object()]
        with pytest.raises(ScaffoldingSpecificationError):
            generate_manifests(spec, PYPI_PROFILE)

    def test_non_specification_rejected(self):
        with pytest.raises(ScaffoldingSpecificationError):
            PythonRequirementsManifestGenerator().generate(
                "not-a-specification", PYPI_PROFILE
            )

    def test_unsupported_ecosystem_rejected(self):
        spec = _spec(external_dependencies=[_dep("tokio", "1.0", "cargo")])
        with pytest.raises(UnsupportedDependencyEcosystemError):
            generate_manifests(
                spec, {"manifest": {"ecosystem": "cargo", "path": "Cargo.toml"}}
            )

    def test_unsupported_ecosystem_message_lists_supported(self):
        spec = _spec()
        with pytest.raises(UnsupportedDependencyEcosystemError) as exc:
            generate_manifests(
                spec, {"manifest": {"ecosystem": "rubygems", "path": "Gemfile"}}
            )
        assert "pypi" in str(exc.value)
        assert "npm" in str(exc.value)

    def test_generator_instance_ecosystem_mismatch(self):
        spec = _spec(external_dependencies=[_dep("react", "^19.0.0", "npm")])
        with pytest.raises(UnsupportedDependencyEcosystemError):
            PythonRequirementsManifestGenerator().generate(spec, NPM_PROFILE)

    def test_dependency_ecosystem_mismatch_rejected(self):
        spec = _spec(external_dependencies=[
            _dep("react", "^19.0.0", "npm"),
        ])
        with pytest.raises(DependencyEcosystemMismatchError):
            generate_manifests(spec, PYPI_PROFILE)

    def test_missing_manifest_configuration_rejected(self):
        spec = _spec(external_dependencies=[_dep("fastapi", ecosystem="pypi")])
        with pytest.raises(ManifestConfigurationError):
            generate_manifests(spec, {"manifest": {}})

    def test_malformed_manifest_ecosystem_rejected(self):
        spec = _spec()
        for bad in (
            {"manifest": {"path": "requirements.txt"}},
            {"manifest": {"ecosystem": "", "path": "requirements.txt"}},
        ):
            with pytest.raises(ManifestConfigurationError):
                generate_manifests(spec, bad)

    def test_malformed_manifest_path_rejected(self):
        spec = _spec()
        for bad in (
            {"manifest": {"ecosystem": "pypi", "path": ""}},
            {"manifest": {"ecosystem": "pypi"}},
            {"manifest": {"ecosystem": "pypi", "path": "../escape.txt"}},
            {"manifest": {"ecosystem": "pypi", "path": "/absolute/path"}},
            {"manifest": {"ecosystem": "pypi", "path": "C:/windows/path"}},
            {"manifest": {"ecosystem": "pypi", "path": "a//b"}},
            "not-a-dict",
            {"manifest": "not-a-dict"},
        ):
            with pytest.raises(ManifestConfigurationError):
                generate_manifests(spec, bad)

    def test_no_manifest_section_is_opt_in(self):
        spec = _spec(external_dependencies=[_dep("fastapi", ecosystem="pypi")])
        assert generate_manifests(spec, {}) == ()
        assert generate_manifests(spec, None) == ()


# ===========================================================================
# 5. Empty dependency list behavior
# ===========================================================================

class TestEmptyDependencies:
    def test_empty_list_with_pypi_contract_generates_empty_manifest(self):
        spec = _spec(external_dependencies=[])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert len(manifests) == 1
        assert manifests[0].path == "requirements.txt"
        assert manifests[0].content == ""

    def test_none_dependencies_with_pypi_contract_generates_empty_manifest(self):
        spec = _spec(external_dependencies=[])
        spec.external_dependencies = None
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert len(manifests) == 1
        assert manifests[0].content == ""

    def test_empty_list_with_node_contract_generates_empty_json(self):
        spec = _spec(external_dependencies=[])
        manifests = generate_manifests(spec, NPM_PROFILE)
        assert manifests[0].content == (
            '{\n  "name": "example-app",\n  "private": true,\n'
            '  "dependencies": {}\n}\n'
        )

    def test_no_manifest_contract_creates_nothing(self):
        spec = _spec(external_dependencies=[])
        assert generate_manifests(spec, {}) == ()
        assert generate_manifests(spec, None) == ()

    def test_no_dependencies_are_invented(self):
        spec = _spec(external_dependencies=[])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert manifests[0].content == ""
        assert "latest" not in manifests[0].content
        assert "*" not in manifests[0].content


# ===========================================================================
# 6. Security: dependency strings are data, never commands
# ===========================================================================

class TestSecurity:
    @pytest.mark.parametrize("dangerous_name", [
        "foo; rm -rf /",
        "foo && malicious-command",
        "foo | malicious-command",
        "$(malicious-command)",
        "`malicious-command`",
        "../../../foo",
        "-e git+https://example.com/pkg",
        "<script>alert(1)</script>",
        "foo$(id)",
    ])
    def test_dangerous_pypi_names_rejected(self, dangerous_name):
        spec = _spec(external_dependencies=[_dep(dangerous_name, ecosystem="pypi")])
        with pytest.raises(UnsafeDependencyValueError):
            generate_manifests(spec, PYPI_PROFILE)

    @pytest.mark.parametrize("dangerous_constraint", [
        "1.0; rm -rf /",
        "$(malicious-command)",
        "`malicious-command`",
        ">=1.0 && rm -rf /",
        "1.0\nimport os",
    ])
    def test_dangerous_pypi_constraints_rejected(self, dangerous_constraint):
        spec = _spec(external_dependencies=[
            _dep("fastapi", dangerous_constraint, "pypi")
        ])
        with pytest.raises(UnsafeDependencyValueError):
            generate_manifests(spec, PYPI_PROFILE)

    @pytest.mark.parametrize("dangerous_name", [
        "../../../foo",
        "foo; rm -rf /",
        "foo && bar",
        "`malicious-command`",
        "<script>",
    ])
    def test_dangerous_npm_names_rejected(self, dangerous_name):
        spec = _spec(external_dependencies=[_dep(dangerous_name, "^1.0.0", "npm")])
        with pytest.raises(UnsafeDependencyValueError):
            generate_manifests(spec, NPM_PROFILE)

    @pytest.mark.parametrize("dangerous_range", [
        "$(malicious-command)",
        "`malicious-command`",
        "1.0; rm -rf /",
        "1.0\nimport os",
    ])
    def test_dangerous_npm_ranges_rejected(self, dangerous_range):
        spec = _spec(external_dependencies=[_dep("react", dangerous_range, "npm")])
        with pytest.raises(UnsafeDependencyValueError):
            generate_manifests(spec, NPM_PROFILE)

    def test_safe_values_are_preserved_as_literal_data(self):
        spec = _spec(external_dependencies=[
            _dep("python-multipart", ">=0.0.7", "pypi"),
        ])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert manifests[0].content == "python-multipart>=0.0.7\n"

    def test_npm_range_with_legal_operators_accepted(self):
        spec = _spec(external_dependencies=[
            _dep("express", ">= 4.0.0 < 5.0.0", "npm"),
            _dep("jest", "1.x || 2.x", "npm"),
        ])
        manifests = generate_manifests(spec, NPM_PROFILE)
        assert ">= 4.0.0 < 5.0.0" in manifests[0].content
        assert "1.x || 2.x" in manifests[0].content


# ===========================================================================
# 7. Integration with the 5.5C assembly boundary
# ===========================================================================

class TestIntegrationWithAssembly:
    def test_manifest_flows_through_assembler_and_writer(self, tmp_path):
        spec = _spec(external_dependencies=[
            _dep("fastapi", "==0.116.1", "pypi"),
            _dep("pydantic", ">=2.0", "pypi"),
        ])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assembler = ApplicationDirectoryAssembler()
        files = assembler.assemble(
            tmp_path / "ws",
            [(m.path, m.content, m.code) for m in manifests],
        )
        assert len(files) == 1
        gf = files[0]
        assert gf.path == "requirements.txt"
        expected = "fastapi==0.116.1\npydantic>=2.0\n"
        assert gf.size == len(expected.encode("utf-8"))
        assert gf.content_hash == _sha256(expected)
        written = (tmp_path / "ws" / "requirements.txt").read_bytes()
        assert written == expected.encode("utf-8")

    def test_manifest_creates_deterministic_parent_directories(self, tmp_path):
        spec = _spec(external_dependencies=[_dep("httpx", ecosystem="pypi")])
        profile = {"manifest": {"ecosystem": "pypi", "path": "config/requirements.txt"}}
        manifests = generate_manifests(spec, profile)
        files = ApplicationDirectoryAssembler().assemble(
            tmp_path / "ws",
            [(m.path, m.content, m.code) for m in manifests],
        )
        assert files[0].path == "config/requirements.txt"
        assert (tmp_path / "ws" / "config" / "requirements.txt").exists()

    def test_engine_flow_with_renderer_and_manifest_generator(self, tmp_path):
        spec = _spec(
            artifacts=[_artifact(code="readme", path="README.md")],
            external_dependencies=[_dep("uvicorn", ecosystem="pypi")],
        )
        engine = ScaffoldingEngine(
            renderer=StaticTextRenderer(),
            manifest_generator=PythonRequirementsManifestGenerator(),
            manifest_profile_config=PYPI_PROFILE,
        )
        result = engine.scaffold(spec, tmp_path / "ws")
        paths = {gf.path for gf in result.files}
        assert paths == {"README.md", "requirements.txt"}
        by_path = {gf.path: gf for gf in result.files}
        assert by_path["requirements.txt"].content_hash == _sha256("uvicorn\n")

    def test_engine_flow_generates_manifests_only_when_configured(self, tmp_path):
        spec = _spec(
            artifacts=[_artifact(code="readme", path="README.md")],
            external_dependencies=[_dep("uvicorn", ecosystem="pypi")],
        )
        engine = ScaffoldingEngine(renderer=StaticTextRenderer())
        result = engine.scaffold(spec, tmp_path / "ws")
        assert {gf.path for gf in result.files} == {"README.md"}

    def test_manifest_template_collision_detected_before_writes(self, tmp_path):
        spec = _spec(
            artifacts=[
                _artifact(code="reqs", path="requirements.txt", artifact_type="CONFIGURATION"),
            ],
            external_dependencies=[_dep("uvicorn", ecosystem="pypi")],
        )
        engine = ScaffoldingEngine(
            renderer=StaticTextRenderer(),
            manifest_generator=PythonRequirementsManifestGenerator(),
            manifest_profile_config=PYPI_PROFILE,
        )
        target = tmp_path / "ws"
        with pytest.raises(DuplicateArtifactPathError):
            engine.scaffold(spec, target)
        assert not target.exists()

    def test_direct_collision_raises_before_write(self, tmp_path):
        spec = _spec(external_dependencies=[_dep("uvicorn", ecosystem="pypi")])
        rendered = [("requirements.txt", "template content", "tpl")]
        manifests = generate_manifests(spec, PYPI_PROFILE)
        combined = rendered + [(m.path, m.content, m.code) for m in manifests]
        target = tmp_path / "ws"
        with pytest.raises(DuplicateArtifactPathError):
            ApplicationDirectoryAssembler().assemble(target, combined)
        assert not target.exists()

    def test_engine_manifest_failure_writes_zero_files(self, tmp_path):
        spec = _spec(
            artifacts=[_artifact(code="readme", path="README.md")],
            external_dependencies=[_dep("react", "^19.0.0", "npm")],
        )
        engine = ScaffoldingEngine(
            renderer=StaticTextRenderer(),
            manifest_generator=PythonRequirementsManifestGenerator(),
            manifest_profile_config=PYPI_PROFILE,
        )
        target = tmp_path / "ws"
        with pytest.raises(ScaffoldingError):
            engine.scaffold(spec, target)
        assert not target.exists()

    def test_sha256_reflects_manifest_bytes(self, tmp_path):
        spec = _spec(external_dependencies=[_dep("pydantic", ">=2.0", "pypi")])
        manifests = generate_manifests(spec, PYPI_PROFILE)
        assert _sha256(manifests[0].content) != _sha256("pydantic>=2.0\n\n")


# ===========================================================================
# 8. Immutability
# ===========================================================================

class TestImmutability:
    def test_specification_not_mutated_by_generation(self):
        spec = _spec(external_dependencies=[
            _dep("fastapi", "==0.116.1", "pypi"),
            _dep("pydantic", ">=2.0", "pypi"),
        ])
        before_spec = spec.model_dump(mode="json")
        before_deps = list(spec.external_dependencies or [])
        generate_manifests(spec, PYPI_PROFILE)
        assert spec.model_dump(mode="json") == before_spec
        assert list(spec.external_dependencies or []) == before_deps

    def test_profile_configuration_not_mutated(self):
        spec = _spec(external_dependencies=[_dep("fastapi", ecosystem="pypi")])
        profile = copy.deepcopy(PYPI_PROFILE)
        generate_manifests(spec, profile)
        assert profile == PYPI_PROFILE

    def test_engine_does_not_mutate_specification(self, tmp_path):
        spec = _spec(
            artifacts=[_artifact(code="readme", path="README.md")],
            external_dependencies=[_dep("uvicorn", ecosystem="pypi")],
        )
        before = spec.model_dump(mode="json")
        engine = ScaffoldingEngine(
            renderer=StaticTextRenderer(),
            manifest_generator=PythonRequirementsManifestGenerator(),
            manifest_profile_config=PYPI_PROFILE,
        )
        engine.scaffold(spec, tmp_path / "ws")
        assert spec.model_dump(mode="json") == before

    def test_node_generation_does_not_mutate(self):
        spec = _spec(external_dependencies=[_dep("react", "^19.0.0", "npm")])
        profile = copy.deepcopy(NPM_PROFILE)
        before = spec.model_dump(mode="json")
        generate_manifests(spec, profile)
        assert spec.model_dump(mode="json") == before
        assert profile == NPM_PROFILE


# ===========================================================================
# 9. Scope — no execution/network/db capability in manifest sources
# ===========================================================================

def _manifests_root() -> Path:
    return (
        Path(__file__).resolve().parent.parent
        / "app" / "services" / "scaffolding" / "manifests"
    )


class TestManifestGeneratorScope:
    def test_manifests_import_no_execution_modules(self):
        forbidden = {"subprocess", "socket", "os", "sys"}
        for source_file in _manifests_root().glob("*.py"):
            tree = ast.parse(source_file.read_text(encoding="utf-8"))
            imports_found = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports_found.add(alias.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imports_found.add(node.module.split(".")[0])
            violations = imports_found & forbidden
            assert not violations, (
                f"{source_file.name} imports forbidden modules: {violations}"
            )

    def test_manifests_import_no_network_modules(self):
        forbidden = {
            "httpx", "requests", "urllib", "aiohttp", "http",
            "google", "openai", "anthropic",
        }
        for source_file in _manifests_root().glob("*.py"):
            tree = ast.parse(source_file.read_text(encoding="utf-8"))
            imports_found = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports_found.add(alias.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imports_found.add(node.module.split(".")[0])
            violations = imports_found & forbidden
            assert not violations, (
                f"{source_file.name} imports forbidden network modules: {violations}"
            )

    def test_manifests_have_no_eval_or_exec_calls(self):
        for source_file in _manifests_root().glob("*.py"):
            source = source_file.read_text(encoding="utf-8")
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func_name = ""
                    if isinstance(node.func, ast.Name):
                        func_name = node.func.id
                    elif isinstance(node.func, ast.Attribute):
                        func_name = node.func.attr
                    assert func_name not in ("eval", "exec", "system", "popen"), (
                        f"{source_file.name} calls {func_name}()"
                    )

    def test_manifests_contain_no_execution_markers(self):
        code_markers = (
            "os.system(", "os.popen(", "os.spawn(", "shell=True",
            "eval(", "exec(", "__import__", "Popen(", "urlopen(",
        )
        for source_file in _manifests_root().glob("*.py"):
            source = source_file.read_text(encoding="utf-8")
            for marker in code_markers:
                assert marker not in source, (
                    f"{source_file.name} contains execution marker {marker!r}"
                )

    def test_manifests_import_no_db_modules(self):
        forbidden_tokens = {
            "sqlalchemy", "AsyncSession", "asyncpg", "app.models",
            "app.repositories", "app.db",
        }
        for source_file in _manifests_root().glob("*.py"):
            text = source_file.read_text(encoding="utf-8")
            for token in forbidden_tokens:
                assert token not in text, (
                    f"{source_file.name} references forbidden DB token: {token!r}"
                )

    def test_generator_boundary_defined_as_abstraction(self):
        assert hasattr(DependencyManifestGenerator, "generate")
        assert PythonRequirementsManifestGenerator().generate
        assert NpmPackageManifestGenerator().generate

    def test_result_objects_are_frozen_and_deterministic(self):
        artifact = ManifestArtifact(path="requirements.txt", content="a\n", code="c")
        with pytest.raises(Exception):
            artifact.content = "changed"
        assert artifact.content == "a\n"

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