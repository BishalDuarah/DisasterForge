"""
Sprint 5 — MockProvider Project-Plan Provenance Adaptation Test Suite.

The deterministic MockProvider ``VALID`` generation response models a real
provider: it derives its ``project_plan_provenance`` (``project_plan_id`` and
``project_plan_version``) from the approved project-plan snapshot embedded in
the generation context prompt, so the generated specification passes the
``GenerationSpecificationValidator`` provenance gate without weakening it.

Covers:
   A.  VALID mode with a supplied plan context (plan-sample-001 / 1) yields
       exactly those provenance values — the manual 400 scenario.
   B.  VALID mode with a different plan id/version (arbitrary UUID + "2")
       yields THOSE values, proving the response is input-derived and not
       hardcoded to the legacy canned plan.
   C.  Legacy bare prompt with no context block keeps the stable legacy
       defaults (plan-2024-001 / 1.0).
   D.  GenerationSpecificationValidator accepts the adapted provenance, and
       the exact same validator still rejects a foreign plan id (rules
       untouched, not weakened).
"""
import pytest

from ai_engine.agents.generation import GenerationSpecificationAgent
from ai_engine.providers.mock import MockProvider
from app.schemas.generation_specification import GenerationSpecification
from app.services.generation_validator import (
    ArchitectureValidationContext,
    GenerationSpecificationValidator,
    ProjectPlanValidationContext,
    TechnologyProfileValidationContext,
    TemplateValidationContext,
    ValidationContext,
)
from tests.fixtures.generation_fixtures import SPECIFICATION_INPUT

pytestmark = pytest.mark.hermetic


LEGACY_PLAN_ID = "plan-2024-001"
LEGACY_PLAN_VERSION = "1.0"


def _input_with_plan(plan_id: str, plan_version: str):
    """Valid canonical input whose project plan carries the supplied id/version."""
    inp = SPECIFICATION_INPUT.model_copy(deep=True)
    inp.project_plan.plan_id = plan_id
    inp.project_plan.plan_version = plan_version
    return inp


def _context_prompt(inp):
    """The exact user prompt the GenerationSpecificationAgent builds."""
    return GenerationSpecificationAgent._build_user_prompt(inp)


def _validation_context_for(inp):
    """A detached ValidationContext aligned with the supplied generation input."""
    plan = inp.project_plan
    arch = inp.architecture
    return ValidationContext(
        project_id=inp.project.project_id,
        approved_requirement_codes=frozenset(
            r.requirement_code for r in inp.requirements
        ),
        architecture=ArchitectureValidationContext(
            architecture_id=arch.architecture_id,
            version=1,
            status="APPROVED",
            component_codes=frozenset(c.component_code for c in arch.components),
            api_codes=frozenset(a.api_code for a in arch.apis),
            data_entity_codes=frozenset(e.entity_code for e in arch.data_entities),
        ),
        project_plan=ProjectPlanValidationContext(
            plan_id=plan.plan_id,
            version=int(plan.plan_version) if plan.plan_version.isdigit() else 1,
            status="APPROVED",
            task_codes=frozenset(t.code for t in plan.tasks),
        ),
        template=TemplateValidationContext(
            code=inp.template.template_code,
            version=inp.template.template_version,
            status="ACTIVE",
            configuration=inp.template.configuration or {},
        ),
        technology_profile=TechnologyProfileValidationContext(
            code=inp.technology_profile.technology_profile_code,
            version=inp.technology_profile.technology_profile_version,
            status="ACTIVE",
            configuration=inp.technology_profile.configuration or {},
        ),
    )


# ---------------------------------------------------------------------------
# A. VALID mode derives the supplied project-plan provenance
# ---------------------------------------------------------------------------

class TestValidModeDerivesSuppliedPlanProvenance:
    @pytest.mark.asyncio
    async def test_valid_mode_with_seeded_plan_derives_plan_provenance(self):
        inp = _input_with_plan("plan-sample-001", "1")
        provider = MockProvider()
        raw = await provider.generate_structured(
            system_instruction="sys",
            user_prompt=_context_prompt(inp),
            response_schema=GenerationSpecification.model_json_schema(),
        )

        provenance = raw["project_plan_provenance"]
        assert provenance["project_plan_id"] == "plan-sample-001"
        assert provenance["project_plan_version"] == "1"
        assert provenance["project_plan_id"] != LEGACY_PLAN_ID

    @pytest.mark.asyncio
    async def test_agent_returns_adapted_plan_provenance(self):
        inp = _input_with_plan("plan-sample-001", "1")
        agent = GenerationSpecificationAgent(provider=MockProvider())
        spec = await agent.execute(inp)

        assert spec.project_plan_provenance is not None
        assert spec.project_plan_provenance.project_plan_id == "plan-sample-001"
        assert spec.project_plan_provenance.project_plan_version == "1"

        # The agent's deterministic output-safety validation accepts the result.
        assert await agent.validate_output(spec, {"input": inp}) is True


# ---------------------------------------------------------------------------
# B. Input-derived, not hardcoded: arbitrary plan id/version
# ---------------------------------------------------------------------------

class TestPlanProvenanceIsInputDerived:
    @pytest.mark.asyncio
    async def test_valid_mode_uses_different_supplied_plan_identity(self):
        inp = _input_with_plan("f51d2253-b9cc-42ca-a2ab-980f43ee1548", "2")
        provider = MockProvider()
        raw = await provider.generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )

        provenance = raw["project_plan_provenance"]
        assert (
            provenance["project_plan_id"]
            == "f51d2253-b9cc-42ca-a2ab-980f43ee1548"
        )
        assert provenance["project_plan_version"] == "2"
        # Proves the response is input-derived, not the legacy canned plan.
        assert provenance["project_plan_id"] != LEGACY_PLAN_ID
        assert provenance["project_plan_version"] != LEGACY_PLAN_VERSION

    @pytest.mark.asyncio
    async def test_adapted_plan_provenance_is_deterministic(self):
        inp = _input_with_plan("plan-sample-001", "1")
        schema = GenerationSpecification.model_json_schema()
        prompt = _context_prompt(inp)
        raw_a = await MockProvider().generate_structured("s", prompt, schema)
        raw_b = await MockProvider().generate_structured("s", prompt, schema)
        assert (
            raw_a["project_plan_provenance"]
            == raw_b["project_plan_provenance"]
        )


# ---------------------------------------------------------------------------
# C. Legacy bare prompt keeps the stable stale defaults
# ---------------------------------------------------------------------------

class TestLegacyBarePromptUnchanged:
    @pytest.mark.asyncio
    async def test_bare_prompt_keeps_legacy_plan_defaults(self):
        provider = MockProvider()
        raw = await provider.generate_structured(
            "s", "p", GenerationSpecification.model_json_schema()
        )
        provenance = raw["project_plan_provenance"]
        assert provenance["project_plan_id"] == LEGACY_PLAN_ID
        assert provenance["project_plan_version"] == LEGACY_PLAN_VERSION

    @pytest.mark.asyncio
    async def test_plan_block_only_prompt_still_adapts(self):
        inp = _input_with_plan("plan-sample-001", "1")
        prompt = _context_prompt(inp)
        plan_block = prompt.split("Application Template:\n", 1)[0]
        provider = MockProvider()
        raw = await provider.generate_structured(
            "s", plan_block, GenerationSpecification.model_json_schema()
        )
        provenance = raw["project_plan_provenance"]
        assert provenance["project_plan_id"] == "plan-sample-001"
        assert provenance["project_plan_version"] == "1"


# ---------------------------------------------------------------------------
# D. The generation validator accepts adapted provenance (rules intact)
# ---------------------------------------------------------------------------

class TestValidatorAcceptsAdaptedPlanProvenance:
    @pytest.mark.asyncio
    async def test_validator_accepts_adapted_provenance(self):
        inp = _input_with_plan("plan-sample-001", "1")
        agent = GenerationSpecificationAgent(provider=MockProvider())
        spec = await agent.execute(inp)

        result = GenerationSpecificationValidator().validate(
            spec, _validation_context_for(inp)
        )
        assert result.valid is True
        assert result.errors == ()

    @pytest.mark.asyncio
    async def test_validator_rejects_foreign_plan_id_after_adaptation(self):
        inp = _input_with_plan("plan-sample-001", "1")
        provider = MockProvider()
        raw = await provider.generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        raw["project_plan_provenance"]["project_plan_id"] = "foreign-plan-id"
        spec = GenerationSpecification.model_validate(raw)

        result = GenerationSpecificationValidator().validate(
            spec, _validation_context_for(inp)
        )
        assert result.valid is False
        assert any(
            "does not belong to the current project" in e for e in result.errors
        )

    @pytest.mark.asyncio
    async def test_validator_rejects_wrong_plan_version_after_adaptation(self):
        inp = _input_with_plan("plan-sample-001", "1")
        provider = MockProvider()
        raw = await provider.generate_structured(
            "sys",
            _context_prompt(inp),
            GenerationSpecification.model_json_schema(),
        )
        raw["project_plan_provenance"]["project_plan_version"] = "999"
        spec = GenerationSpecification.model_validate(raw)

        result = GenerationSpecificationValidator().validate(
            spec, _validation_context_for(inp)
        )
        assert result.valid is False
        assert any("version does not match" in e for e in result.errors)