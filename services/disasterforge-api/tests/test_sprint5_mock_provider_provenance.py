"""
Sprint 5.3C — MockProvider Input-Derived Provenance Test Suite.

Verifies that the deterministic MockProvider ``VALID`` generation response
derives its template and technology-profile provenance from the template and
technology profile supplied in the generation context (embedded in the prompt)
rather than from hardcoded codes.

Covers:
   A.  VALID mode with the seeded DisasterForge template/profile pair
       (disaster-response-web / react-fastapi-postgresql) yields exactly those
       provenance codes — the manual 502 scenario.
   B.  VALID mode with an unrelated template/profile pair yields THOSE codes,
       proving the response is input-derived and not hardcoded.
   C.  WRONG_TEMPLATE / WRONG_PROFILE modes still deliberately produce a
       mismatched provenance and are rejected by the generation-agent
       output-safety validation.
   D.  Error modes remain unchanged and deterministic (no context prompt =>
       stable legacy defaults).
   E.  Agent output-safety validation still accepts input-derived provenance.

No database, filesystem, network, or filesystem access.
"""
import pytest

from ai_engine.agents.generation import (
    GenerationSpecificationAgent,
    GenerationSpecificationValidationError,
)
from ai_engine.providers.mock import MockProvider
from app.schemas.generation_specification import GenerationSpecification
from tests.fixtures.generation_fixtures import SPECIFICATION_INPUT


DECLARED_MODES = frozenset({
    "VALID",
    "CANONICAL",
    "INVALID_JSON",
    "INVALID_SCHEMA",
    "INVALID_ARTIFACT_REFERENCE",
    "DUPLICATE_ARTIFACT_PATH",
    "CIRCULAR_DEPENDENCY",
    "FABRICATED_REFERENCE",
    "WRONG_TEMPLATE",
    "WRONG_PROFILE",
})


def _input_with_provenance(
    template_code: str,
    profile_code: str,
    template_version: str = "1.0",
    profile_version: str = "1.0",
):
    """Valid canonical input with the supplied template/profile provenance.

    The canonical SPECIFICATION_INPUT already carries every source code the
    deterministic generation payload references (FR-001..003, CMP-001..003,
    API-001/002, ENT-001/002, TASK-001..005), so traceability stays consistent
    regardless of the template/profile codes supplied here.
    """
    inp = SPECIFICATION_INPUT.model_copy(deep=True)
    inp.template.template_code = template_code
    inp.template.template_version = template_version
    inp.technology_profile.technology_profile_code = profile_code
    inp.technology_profile.technology_profile_version = profile_version
    return inp


def _context_prompt(inp):
    """The exact user prompt the GenerationSpecificationAgent builds."""
    return GenerationSpecificationAgent._build_user_prompt(inp)


# ---------------------------------------------------------------------------
# A + B. VALID mode derives supplied template/profile provenance
# ---------------------------------------------------------------------------

class TestValidModeDerivesSuppliedProvenance:
    """Requirements A and B: the generated specification uses the supplied
    template/profile codes, not hardcoded ones."""

    @pytest.mark.asyncio
    async def test_valid_mode_with_seeded_disasterforge_codes(self):
        inp = _input_with_provenance(
            "disaster-response-web", "react-fastapi-postgresql"
        )
        agent = GenerationSpecificationAgent(provider=MockProvider())
        spec = await agent.execute(inp)

        assert spec.template_provenance is not None
        assert spec.template_provenance.template_code == "disaster-response-web"
        assert spec.template_provenance.template_version == "1.0"

        assert spec.technology_profile_provenance is not None
        assert (
            spec.technology_profile_provenance.technology_profile_code
            == "react-fastapi-postgresql"
        )
        assert spec.technology_profile_provenance.technology_profile_version == "1.0"

        # The agent's deterministic output-safety validation accepts the result.
        assert await agent.validate_output(spec, {"input": inp}) is True

    @pytest.mark.asyncio
    async def test_valid_mode_uses_different_supplied_codes(self):
        inp = _input_with_provenance(
            "custom-relay-template",
            "tailwind-react-django",
            template_version="2.0",
            profile_version="3.1",
        )
        agent = GenerationSpecificationAgent(provider=MockProvider())
        spec = await agent.execute(inp)

        assert spec.template_provenance.template_code == "custom-relay-template"
        assert spec.template_provenance.template_version == "2.0"
        assert (
            spec.technology_profile_provenance.technology_profile_code
            == "tailwind-react-django"
        )
        assert spec.technology_profile_provenance.technology_profile_version == "3.1"

        # Proves the response is input-derived, not hardcoded to the legacy
        # canonical payload's codes.
        assert spec.template_provenance.template_code != "rescue-coordination-webapp"
        assert (
            spec.technology_profile_provenance.technology_profile_code
            != "python-http-api-stack"
        )
        assert await agent.validate_output(spec, {"input": inp}) is True

    @pytest.mark.asyncio
    async def test_provider_reads_supplied_codes_from_prompt(self):
        inp = _input_with_provenance(
            "disaster-response-web", "react-fastapi-postgresql"
        )
        provider = MockProvider()
        raw = await provider.generate_structured(
            system_instruction="sys",
            user_prompt=_context_prompt(inp),
            response_schema=GenerationSpecification.model_json_schema(),
        )
        assert raw["template_provenance"] == {
            "template_code": "disaster-response-web",
            "template_version": "1.0",
        }
        assert raw["technology_profile_provenance"] == {
            "technology_profile_code": "react-fastapi-postgresql",
            "technology_profile_version": "1.0",
        }


# ---------------------------------------------------------------------------
# C. WRONG_TEMPLATE / WRONG_PROFILE still negative
# ---------------------------------------------------------------------------

class TestWrongModesStillNegative:
    """Requirements C: wrong-provenance modes keep producing deliberate
    mismatches so the output-safety validator can still be tested."""

    @pytest.mark.asyncio
    async def test_wrong_template_produces_deliberate_mismatch_with_context(self):
        inp = _input_with_provenance(
            "disaster-response-web", "react-fastapi-postgresql"
        )
        provider = MockProvider(mode="WRONG_TEMPLATE")
        raw = await provider.generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        assert raw["template_provenance"]["template_code"] == "wrong-template-code"
        assert (
            raw["template_provenance"]["template_code"]
            != inp.template.template_code
        )

    @pytest.mark.asyncio
    async def test_wrong_profile_produces_deliberate_mismatch_with_context(self):
        inp = _input_with_provenance(
            "disaster-response-web", "react-fastapi-postgresql"
        )
        provider = MockProvider(mode="WRONG_PROFILE")
        raw = await provider.generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        assert (
            raw["technology_profile_provenance"]["technology_profile_code"]
            == "wrong-profile-code"
        )
        assert (
            raw["technology_profile_provenance"]["technology_profile_code"]
            != inp.technology_profile.technology_profile_code
        )

    @pytest.mark.asyncio
    async def test_wrong_template_rejected_by_agent_output_safety(self):
        inp = _input_with_provenance(
            "disaster-response-web", "react-fastapi-postgresql"
        )
        agent = GenerationSpecificationAgent(
            provider=MockProvider(mode="WRONG_TEMPLATE")
        )
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(inp)

    @pytest.mark.asyncio
    async def test_wrong_profile_rejected_by_agent_output_safety(self):
        inp = _input_with_provenance(
            "disaster-response-web", "react-fastapi-postgresql"
        )
        agent = GenerationSpecificationAgent(
            provider=MockProvider(mode="WRONG_PROFILE")
        )
        with pytest.raises(GenerationSpecificationValidationError):
            await agent.execute(inp)


# ---------------------------------------------------------------------------
# D. Error modes unchanged + determinism
# ---------------------------------------------------------------------------

class TestErrorModesUnchanged:
    """Requirement D: existing error modes keep their behavior; no-context
    provider calls stay deterministic via the stable legacy defaults."""

    def test_all_modes_still_supported(self):
        assert MockProvider.GENERATION_MODES == DECLARED_MODES
        assert MockProvider().mode == "VALID"

    @pytest.mark.asyncio
    async def test_invalid_json_unaffected(self):
        provider = MockProvider(mode="INVALID_JSON")
        raw = await provider.generate_structured(
            "s", "p", GenerationSpecification.model_json_schema()
        )
        assert raw == "this is not valid json"

    @pytest.mark.asyncio
    async def test_invalid_schema_unaffected(self):
        provider = MockProvider(mode="INVALID_SCHEMA")
        raw = await provider.generate_structured(
            "s", "p", GenerationSpecification.model_json_schema()
        )
        assert raw == {"schema_version": "1.0"}

    @pytest.mark.asyncio
    async def test_fallback_defaults_without_context_prompt(self):
        provider = MockProvider()
        raw = await provider.generate_structured(
            "s", "p", GenerationSpecification.model_json_schema()
        )
        assert (
            raw["template_provenance"]["template_code"]
            == "rescue-coordination-webapp"
        )
        assert (
            raw["technology_profile_provenance"]["technology_profile_code"]
            == "python-http-api-stack"
        )

    @pytest.mark.asyncio
    async def test_derived_provenance_is_deterministic(self):
        inp = _input_with_provenance(
            "disaster-response-web", "react-fastapi-postgresql"
        )
        schema = GenerationSpecification.model_json_schema()
        prompt = _context_prompt(inp)
        raw_a = await MockProvider().generate_structured("s", prompt, schema)
        raw_b = await MockProvider().generate_structured("s", prompt, schema)
        assert raw_a["template_provenance"] == raw_b["template_provenance"]
        assert (
            raw_a["technology_profile_provenance"]
            == raw_b["technology_profile_provenance"]
        )