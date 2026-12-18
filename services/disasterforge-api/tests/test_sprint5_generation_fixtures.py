"""
Sprint 5.3C — Deterministic Generation Specification Fixtures Test Suite.

Establishes the deterministic mock-provider / fixture test boundary around the
generation pipeline:

    GenerationSpecificationInput (fixture)
        -> GenerationSpecificationAgent
        -> MockProvider
        -> GenerationSpecification

All fixtures and provider responses are deterministic (no time, randomness,
UUIDs, environment, filesystem, database, or network dependency in the agent
path itself).

Covers:
   1.  Canonical input fixture contains every code the output references.
   2.  Canonical output validates as a GenerationSpecification.
   3.  Canonical output has the required shape (modules, artifacts, deps).
   4.  Same input to the mock provider produces equivalent output.
   5.  Repeated provider calls produce identical logical payloads.
   6.  Provider metadata is identical between calls.
   7.  Agent serialization (model_dump json) is stable across runs.
   8.  Module/artifact/dependency/traceability ordering is deterministic.
   9.  Provider call tracking (was called, count, requested schema).
  10.  Invalid JSON -> GenerationOutputParseError.
  11.  Missing-field schema -> GenerationSpecificationValidationError.
  12.  Nonexistent module reference -> GenerationSpecificationValidationError.
  13.  Duplicate artifact path -> GenerationSpecificationValidationError.
  14.  Circular artifact dependency -> GenerationSpecificationValidationError.
  15.  Fabricated traceability reference -> GenerationSpecificationValidationError.
  16.  Wrong template provenance -> GenerationSpecificationValidationError.
  17.  Wrong technology-profile provenance -> GenerationSpecificationValidationError.
  18.  Valid fixture pipeline succeeds; provider called exactly once.
  19.  Pipeline output validates; metadata preserved.
  20.  Traceability and dependencies remain intact.
  21.  Template, profile, and project-plan provenance remain intact.
  22.  Agent path is in-memory (no Gemini/httpx/DB imports).
  23.  Fixtures contain no secret keys, absolute paths, or executables.
  24.  Malicious dependency names remain rejected.

No database writes, no filesystem access, no network calls.
"""
import inspect
import json

import pytest

from ai_engine.agents.generation import (
    GenerationOutputParseError,
    GenerationSpecificationAgent,
    GenerationSpecificationValidationError,
    GenerationSpecificationInput,
)
from ai_engine.providers.mock import MockProvider
from app.schemas.generation_specification import (
    ExternalPackageDependency,
    GenerationSpecification,
)
from tests.fixtures.generation_fixtures import (
    INVALID_ARTIFACT_REFERENCES_NONEXISTENT_MODULE,
    INVALID_CIRCULAR_DEPENDENCY,
    INVALID_DUPLICATE_ARTIFACT_PATH,
    INVALID_JSON,
    INVALID_SCHEMA_MISSING_FIELDS,
    SPECIFICATION_INPUT,
    SPECIFICATION_OUTPUT,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _canonical_output_dict():
    """Canonical output payload without the provider-only _metadata key."""
    payload = json.loads(json.dumps(SPECIFICATION_OUTPUT))
    payload.pop("_metadata", None)
    return payload


def _all_artifact_dependencies(spec):
    deps = []
    for artifact in spec.artifacts:
        deps.extend(artifact.dependencies or [])
    return deps


# ---------------------------------------------------------------------------
# Canonical fixture validity
# ---------------------------------------------------------------------------

class TestCanonicalFixture:
    """The canonical input and output are aligned and schema-valid."""

    def test_input_contains_all_output_references(self):
        source = GenerationSpecificationAgent._collect_source_codes(SPECIFICATION_INPUT)
        output = GenerationSpecification.model_validate(_canonical_output_dict())

        references = []
        if output.traceability is not None:
            references.append(output.traceability)
        for module in output.modules:
            if module.traceability is not None:
                references.append(module.traceability)
        for artifact in output.artifacts:
            if artifact.traceability is not None:
                references.append(artifact.traceability)

        for ref in references:
            for code in (ref.requirement_codes or []):
                assert code in source["requirement_codes"], code
            for code in (ref.architecture_component_codes or []):
                assert code in source["component_codes"], code
            for code in (ref.architecture_api_codes or []):
                assert code in source["api_codes"], code
            for code in (ref.architecture_data_entity_codes or []):
                assert code in source["entity_codes"], code
            for code in (ref.task_codes or []):
                assert code in source["task_codes"], code

        if output.project_plan_provenance is not None:
            for code in (output.project_plan_provenance.task_codes or []):
                assert code in source["task_codes"], code

    def test_output_validates_as_generation_specification(self):
        spec = GenerationSpecification.model_validate(_canonical_output_dict())
        assert spec.schema_version == "1.0"
        assert spec.application.code == "sample-generic-app"
        assert len(spec.modules) == 2
        assert len(spec.artifacts) >= 5

    def test_output_has_required_shape(self):
        spec = GenerationSpecification.model_validate(_canonical_output_dict())

        assert len(spec.modules) == 2
        assert {m.code for m in spec.modules} == {"core", "data"}

        assert len(spec.artifacts) >= 5
        artifact_types = {a.artifact_type for a in spec.artifacts}
        assert {"SOURCE", "TEST"} <= artifact_types
        assert "CONFIGURATION" in artifact_types
        assert "DATABASE" in artifact_types

        internal_deps = _all_artifact_dependencies(spec)
        assert len(internal_deps) >= 2
        for dep in internal_deps:
            assert dep.source_artifact_code in {a.code for a in spec.artifacts}
            assert dep.target_artifact_code in {a.code for a in spec.artifacts}

        assert len(spec.external_dependencies or []) >= 3

        spec_trace = spec.traceability
        assert spec_trace is not None
        assert len(spec_trace.requirement_codes or []) >= 1
        assert len(spec_trace.architecture_component_codes or []) >= 1
        assert len(spec_trace.architecture_api_codes or []) >= 1
        assert len(spec_trace.architecture_data_entity_codes or []) >= 1
        assert len(spec_trace.task_codes or []) >= 1


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------

class TestDeterminism:
    """Same input + same mock provider => equivalent, stably ordered output."""

    @pytest.mark.asyncio
    async def test_same_input_mock_produces_equivalent_output(self):
        schema = GenerationSpecification.model_json_schema()
        provider = MockProvider(mode="CANONICAL")
        raw_a = await provider.generate_structured(
            system_instruction="sys", user_prompt="prompt", response_schema=schema
        )
        raw_b = await provider.generate_structured(
            system_instruction="sys", user_prompt="prompt", response_schema=schema
        )
        spec_a = GenerationSpecification.model_validate(raw_a)
        spec_b = GenerationSpecification.model_validate(raw_b)
        assert spec_a.model_dump(mode="json") == spec_b.model_dump(mode="json")
        assert raw_a == raw_b

    @pytest.mark.asyncio
    async def test_metadata_identical_between_calls(self):
        schema = GenerationSpecification.model_json_schema()
        provider = MockProvider(mode="CANONICAL")
        raw_a = await provider.generate_structured("s", "p", schema)
        raw_b = await provider.generate_structured("s", "p", schema)
        meta_a = raw_a.get("_metadata")
        meta_b = raw_b.get("_metadata")
        assert meta_a == meta_b
        assert meta_a == {
            "model_provider": "mock",
            "model_name": "mock-model",
            "latency_ms": 80,
            "input_tokens": 300,
            "output_tokens": 700,
            "total_tokens": 1000,
        }

    @pytest.mark.asyncio
    async def test_serialization_stable_across_agent_runs(self):
        agent = GenerationSpecificationAgent(provider=MockProvider(mode="CANONICAL"))
        spec_a = await agent.execute(SPECIFICATION_INPUT)
        spec_b = await agent.execute(SPECIFICATION_INPUT)
        assert spec_a.model_dump(mode="json") == spec_b.model_dump(mode="json")

    @pytest.mark.asyncio
    async def test_ordering_deterministic(self):
        agent = GenerationSpecificationAgent(provider=MockProvider(mode="CANONICAL"))
        spec_a = await agent.execute(SPECIFICATION_INPUT)
        spec_b = await agent.execute(SPECIFICATION_INPUT)

        def ordering(spec):
            return {
                "modules": [m.code for m in spec.modules],
                "artifacts": [a.code for a in spec.artifacts],
                "external_deps": [d.name for d in (spec.external_dependencies or [])],
                "spec_traceability": [
                    spec.traceability.requirement_codes,
                    spec.traceability.architecture_component_codes,
                    spec.traceability.architecture_api_codes,
                    spec.traceability.architecture_data_entity_codes,
                    spec.traceability.task_codes,
                ],
                "internal_deps": sorted(
                    (d.source_artifact_code, d.target_artifact_code)
                    for d in _all_artifact_dependencies(spec)
                ),
            }

        assert ordering(spec_a) == ordering(spec_b)
        assert [m.code for m in spec_a.modules] == ["core", "data"]


# ---------------------------------------------------------------------------
# Provider call tracking
# ---------------------------------------------------------------------------

class TestProviderCallTracking:
    """Tests can observe provider invocation without changing the interface."""

    @pytest.mark.asyncio
    async def test_provider_call_tracking(self):
        provider = MockProvider()
        schema = GenerationSpecification.model_json_schema()
        assert provider.call_count == 0
        await provider.generate_structured("s", "p", schema)
        assert provider.call_count == 1
        assert provider.last_response_schema == schema
        assert provider.last_system_instruction == "s"
        assert provider.last_user_prompt == "p"


# ---------------------------------------------------------------------------
# Failure integration path (deterministic invalid provider responses)
# ---------------------------------------------------------------------------

class TestFailureIntegration:
    """Invalid provider output fails the agent deterministically; no side effects."""

    @pytest.mark.asyncio
    async def test_invalid_json_raises_parse_error(self):
        provider = MockProvider(mode="INVALID_JSON")
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationOutputParseError):
            await agent.execute(SPECIFICATION_INPUT)

    @pytest.mark.asyncio
    async def test_invalid_schema_raises_validation_error(self):
        with pytest.raises(Exception):
            GenerationSpecification.model_validate(INVALID_SCHEMA_MISSING_FIELDS)
        provider = MockProvider(mode="INVALID_SCHEMA")
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(SPECIFICATION_INPUT)

    @pytest.mark.asyncio
    async def test_invalid_artifact_reference_raises_validation_error(self):
        with pytest.raises(Exception):
            GenerationSpecification.model_validate(
                INVALID_ARTIFACT_REFERENCES_NONEXISTENT_MODULE
            )
        provider = MockProvider(mode="INVALID_ARTIFACT_REFERENCE")
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(SPECIFICATION_INPUT)

    @pytest.mark.asyncio
    async def test_duplicate_artifact_path_raises_validation_error(self):
        with pytest.raises(Exception):
            GenerationSpecification.model_validate(INVALID_DUPLICATE_ARTIFACT_PATH)
        provider = MockProvider(mode="DUPLICATE_ARTIFACT_PATH")
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(SPECIFICATION_INPUT)

    @pytest.mark.asyncio
    async def test_circular_dependency_raises_validation_error(self):
        with pytest.raises(Exception):
            GenerationSpecification.model_validate(INVALID_CIRCULAR_DEPENDENCY)
        provider = MockProvider(mode="CIRCULAR_DEPENDENCY")
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(SPECIFICATION_INPUT)

    @pytest.mark.asyncio
    async def test_fabricated_reference_raises_validation_error(self):
        provider = MockProvider(mode="FABRICATED_REFERENCE")
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(SPECIFICATION_INPUT)

    @pytest.mark.asyncio
    async def test_wrong_template_provenance_raises_validation_error(self):
        provider = MockProvider(mode="WRONG_TEMPLATE")
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(SPECIFICATION_INPUT)

    @pytest.mark.asyncio
    async def test_wrong_profile_provenance_raises_validation_error(self):
        provider = MockProvider(mode="WRONG_PROFILE")
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(SPECIFICATION_INPUT)

    @pytest.mark.asyncio
    async def test_failure_has_no_persistence_side_effects(self):
        provider = MockProvider(mode="INVALID_SCHEMA")
        agent = GenerationSpecificationAgent(provider=provider)
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(SPECIFICATION_INPUT)
        assert provider.call_count == 1


# ---------------------------------------------------------------------------
# Agent integration (valid fixture)
# ---------------------------------------------------------------------------

class TestAgentIntegration:
    """The complete in-memory pipeline works with the canonical fixture."""

    @pytest.mark.asyncio
    async def test_pipeline_succeeds_and_called_once(self):
        provider = MockProvider(mode="CANONICAL")
        agent = GenerationSpecificationAgent(provider=provider)
        result = await agent.execute(SPECIFICATION_INPUT)
        assert isinstance(result, GenerationSpecification)
        assert provider.call_count == 1
        assert provider.last_response_schema == GenerationSpecification.model_json_schema()

    @pytest.mark.asyncio
    async def test_metadata_preserved(self):
        agent = GenerationSpecificationAgent(provider=MockProvider(mode="CANONICAL"))
        result = await agent.execute(SPECIFICATION_INPUT)
        meta = result.__dict__.get("_metadata", {})
        assert meta.get("agent_type") == agent.identity.name
        assert meta.get("agent_version") == "generation-specification-v1"
        assert meta.get("provider") == "MockProvider"
        assert meta.get("model") == "mock-model"
        assert meta.get("model_provider") == "mock"
        assert meta.get("model_name") == "mock-model"
        assert meta.get("input_tokens") == 300
        assert meta.get("output_tokens") == 700
        assert meta.get("total_tokens") == 1000
        assert isinstance(meta.get("latency_ms"), int)

    @pytest.mark.asyncio
    async def test_traceability_and_dependencies_intact(self):
        agent = GenerationSpecificationAgent(provider=MockProvider(mode="CANONICAL"))
        result = await agent.execute(SPECIFICATION_INPUT)

        assert result.traceability.requirement_codes == [
            "FR-001", "FR-002", "FR-003", "NFR-001"
        ]
        internal_deps = _all_artifact_dependencies(result)
        assert len(internal_deps) >= 2
        assert {d.name for d in (result.external_dependencies or [])} == {
            "fastapi", "pydantic", "sqlalchemy"
        }
        assert await agent.validate_output(result, {"input": SPECIFICATION_INPUT}) is True

    @pytest.mark.asyncio
    async def test_provenance_intact(self):
        agent = GenerationSpecificationAgent(provider=MockProvider(mode="CANONICAL"))
        result = await agent.execute(SPECIFICATION_INPUT)

        assert result.template_provenance is not None
        assert result.template_provenance.template_code == "generic-backend-app"
        assert result.template_provenance.template_version == "1.0"

        assert result.technology_profile_provenance is not None
        assert result.technology_profile_provenance.technology_profile_code == "python-web-stack"
        assert result.technology_profile_provenance.technology_profile_version == "1.0"

        assert result.project_plan_provenance is not None
        assert result.project_plan_provenance.project_plan_id == "plan-sample-001"
        assert result.project_plan_provenance.task_codes == [
            "TASK-001", "TASK-002", "TASK-003"
        ]


# ---------------------------------------------------------------------------
# Provider isolation
# ---------------------------------------------------------------------------

class TestProviderIsolation:
    """The agent path is fully in-memory: no Gemini, no network, no DB."""

    def test_agent_has_no_network_or_gemini_imports(self):
        from ai_engine.agents import generation as generation_module

        source = inspect.getsource(generation_module)
        lowered = source.lower()
        for forbidden in ("gemini", "httpx", "aiohttp", "urllib", "requests"):
            assert forbidden not in lowered, forbidden
        assert "openai" not in lowered

    def test_canonical_output_has_no_absolute_paths(self):
        spec = GenerationSpecification.model_validate(_canonical_output_dict())
        for artifact in spec.artifacts:
            assert not artifact.path.startswith(("/", "\\"))
            assert ".." not in artifact.path

    def test_input_is_pure_pydantic_in_memory(self):
        assert isinstance(SPECIFICATION_INPUT, GenerationSpecificationInput)
        json.dumps(SPECIFICATION_INPUT.model_dump(mode="json"))


# ---------------------------------------------------------------------------
# Security
# ---------------------------------------------------------------------------

class TestSecurity:
    """Fixtures are secret-free and malicious dependency names are rejected."""

    def test_fixtures_contain_no_secret_keys(self):
        from app.schemas.generation_specification import _contains_secret

        def _assert_no_forbidden_keys(data):
            if isinstance(data, dict):
                for key, value in data.items():
                    normalized = str(key).strip().lower().replace("-", "_")
                    assert normalized not in {
                        "api_key", "password", "passwd", "passphrase", "token",
                        "access_token", "refresh_token", "auth_token", "secret",
                        "secrets", "credential", "credentials", "private_key",
                        "authorization", "authorization_header",
                    }, key
                    _assert_no_forbidden_keys(value)
            elif isinstance(data, list):
                for item in data:
                    _assert_no_forbidden_keys(item)

        input_payload = SPECIFICATION_INPUT.model_dump(mode="json")
        assert _contains_secret(input_payload) is False
        assert _contains_secret(SPECIFICATION_OUTPUT) is False
        _assert_no_forbidden_keys(input_payload)
        _assert_no_forbidden_keys(SPECIFICATION_OUTPUT)

    @pytest.mark.asyncio
    async def test_malicious_dependency_names_rejected(self):
        agent = GenerationSpecificationAgent(provider=MockProvider())
        spec = GenerationSpecification.model_validate(_canonical_output_dict())
        malicious = [
            "pip install django",
            "npm install react",
            "$(command)",
            "`command`",
            "foo;bar",
            "foo && bar",
        ]
        for name in malicious:
            spec.external_dependencies = [
                ExternalPackageDependency(name=name, ecosystem="pypi")
            ]
            assert await agent.validate_output(spec, {"input": SPECIFICATION_INPUT}) is False, name