"""
Sprint 5.3B — Generation Specification Agent.

The AI reasoning layer that transforms approved project sources (requirements,
architecture, project plan, application template, technology profile) into a
single deterministic ``GenerationSpecification``.

This module intentionally does NOT:
  - write files
  - execute code or shell commands
  - access the filesystem
  - access the database
  - install packages
  - deploy anything

It receives structured snapshots (never SQLAlchemy ORM objects), constructs a
deterministic prompt, invokes the existing ``LLMProvider`` abstraction, and
parses/validates the provider response into the Sprint 5.3A
``GenerationSpecification`` contract (``app.schemas.generation_specification``).

Boundary (per Sprint 5.3B):
    Approved Sources -> GenerationSpecificationAgent -> GenerationSpecification

The agent never persists, never scaffolds, and never generates applications.
"""
import json
import re
import time
from typing import Any, Dict, List, Optional

import pydantic
from pydantic import BaseModel, Field, field_validator

from ai_engine.agents.base import BaseAgent, AgentIdentity
from ai_engine.providers.base import LLMProvider, LLMProviderError
from app.schemas import generation_specification as gen_schema
from app.schemas.generation_specification import (
    GenerationSpecification,
    GenerationSpecificationError,
)


# =====================================================================
# 1. Agent-level errors (deterministic)
# =====================================================================

class GenerationAgentError(Exception):
    """Base error for the generation-specification agent layer."""


class InvalidGenerationInput(GenerationAgentError):
    """Raised before provider invocation when required source context is
    missing, malformed, or unsafe (including secret-bearing configuration)."""


class GenerationProviderError(GenerationAgentError):
    """Wraps a provider failure safely, without exposing credentials, API keys,
    authorization headers, or raw provider internals."""


class GenerationOutputParseError(GenerationAgentError):
    """Raised when the provider response cannot be parsed as a structured JSON
    object conforming to the GenerationSpecification shape."""


class GenerationSpecificationValidationError(GenerationAgentError):
    """Raised when provider JSON is structurally parseable but violates the
    Sprint 5.3A GenerationSpecification contract or generation-agent output
    safety rules."""


# =====================================================================
# 2. Snapshot structures (structured, DB-free, deterministic)
# =====================================================================

def _clean_required_text(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Value must be a non-empty string.")
    value = value.strip()
    if not value:
        raise ValueError("Value must not be empty or whitespace-only.")
    return value


class ProjectContextSnapshot(BaseModel):
    """Approved project context used to frame generation decisions."""

    project_id: str = Field(..., description="Project identifier (code or UUID string).")
    project_name: str = Field(..., description="Approved project name.")
    project_description: str = Field(
        default="",
        max_length=2000,
        description="Approved project description.",
    )
    disaster_type: str = Field(
        default="",
        max_length=100,
        description="Disaster/domain type of the project.",
    )

    @field_validator("project_id", "project_name", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class RequirementSnapshot(BaseModel):
    """A single approved requirement."""

    id: str = Field(..., description="Requirement record identifier (UUID string).")
    requirement_code: str = Field(..., description="Approved requirement code (e.g. FR-001).")
    title: str = Field(..., description="Approved requirement title.")
    description: str = Field(..., description="Approved requirement description.")
    requirement_type: str = Field(
        ...,
        description="Requirement type (FUNCTIONAL, NON_FUNCTIONAL, CONSTRAINT).",
    )
    priority: str = Field(..., description="Priority (LOW, MEDIUM, HIGH, CRITICAL).")

    @field_validator(
        "id", "requirement_code", "title", "description",
        "requirement_type", "priority", mode="before",
    )
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class ArchitectureComponentSnapshot(BaseModel):
    component_code: str = Field(..., description="Architecture component code (e.g. CMP-001).")
    name: str = Field(..., description="Component name.")
    component_type: str = Field(..., description="Component type (e.g. BACKEND, FRONTEND).")
    description: str = Field(..., description="Component scope description.")
    responsibilities: List[str] = Field(default_factory=list, description="Component responsibilities.")
    technology: str = Field(default="", description="Recommended technology for the component.")

    @field_validator("component_code", "name", "component_type", "description", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class ArchitectureRelationshipSnapshot(BaseModel):
    source_component_code: str = Field(..., description="Source component code.")
    target_component_code: str = Field(..., description="Target component code.")
    relationship_type: str = Field(..., description="Relationship type (e.g. CALLS).")
    description: str = Field(..., description="Relationship description.")

    @field_validator(
        "source_component_code", "target_component_code",
        "relationship_type", "description", mode="before",
    )
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class ArchitectureDataEntitySnapshot(BaseModel):
    entity_code: str = Field(..., description="Data entity code (e.g. ENT-001).")
    name: str = Field(..., description="Entity name.")
    description: str = Field(..., description="Entity purpose.")
    attributes: Dict[str, str] = Field(
        default_factory=dict,
        description="Attribute name -> type map.",
    )

    @field_validator("entity_code", "name", "description", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class ArchitectureApiSnapshot(BaseModel):
    api_code: str = Field(..., description="Architecture API code (e.g. API-001).")
    name: str = Field(..., description="API name.")
    method: str = Field(..., description="HTTP method.")
    path: str = Field(..., description="API path starting with '/'.")
    description: str = Field(..., description="API purpose.")
    authentication_required: bool = Field(False, description="Whether auth is required.")

    @field_validator("api_code", "name", "method", "path", "description", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class ArchitectureDecisionSnapshot(BaseModel):
    decision_code: str = Field(..., description="Architecture decision record code (e.g. ADR-001).")
    title: str = Field(..., description="Decision title.")
    context: str = Field(..., description="Background context.")
    decision: str = Field(..., description="The chosen approach.")
    rationale: str = Field(..., description="Reasons and trade-offs.")
    alternatives: str = Field(..., description="Alternatives considered.")
    consequences: str = Field(..., description="Downstream impact.")

    @field_validator(
        "decision_code", "title", "context", "decision",
        "rationale", "alternatives", "consequences", mode="before",
    )
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class ArchitectureSnapshot(BaseModel):
    """Approved architecture snapshot with traceability codes preserved."""

    architecture_id: str = Field(..., description="Architecture identifier (code or UUID string).")
    version: int = Field(..., description="Architecture version.")
    architecture_style: str = Field(..., description="Selected architecture style.")
    title: str = Field(..., description="Architecture title.")
    description: str = Field(..., description="Architecture summary.")
    components: List[ArchitectureComponentSnapshot] = Field(
        default_factory=list, description="Approved architecture components.",
    )
    component_relationships: List[ArchitectureRelationshipSnapshot] = Field(
        default_factory=list, description="Approved component relationships.",
    )
    data_entities: List[ArchitectureDataEntitySnapshot] = Field(
        default_factory=list, description="Approved data entities.",
    )
    apis: List[ArchitectureApiSnapshot] = Field(
        default_factory=list, description="Approved APIs.",
    )
    architecture_decisions: List[ArchitectureDecisionSnapshot] = Field(
        default_factory=list, description="Approved architecture decision records.",
    )

    @field_validator("architecture_id", "architecture_style", "title", "description", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class PlanMilestoneSnapshot(BaseModel):
    code: str = Field(..., description="Milestone code (e.g. M-001).")
    name: str = Field(..., description="Milestone name.")
    description: str = Field(..., description="Milestone description.")
    order_index: int = Field(..., description="Ordering index.")

    @field_validator("code", "name", "description", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class PlanEpicSnapshot(BaseModel):
    code: str = Field(..., description="Epic code (e.g. EPIC-001).")
    name: str = Field(..., description="Epic name.")
    description: str = Field(..., description="Epic scope.")
    priority: str = Field(..., description="Priority (CRITICAL, HIGH, MEDIUM, LOW).")
    milestone_code: str = Field(..., description="Owning milestone code.")
    order_index: int = Field(..., description="Ordering index.")

    @field_validator("code", "name", "description", "priority", "milestone_code", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class PlanTaskSnapshot(BaseModel):
    code: str = Field(..., description="Task code (e.g. TASK-001).")
    title: str = Field(..., description="Task title.")
    description: str = Field(..., description="Task description.")
    task_type: str = Field(..., description="Task type (e.g. API, BACKEND).")
    priority: str = Field(..., description="Priority.")
    epic_code: str = Field(..., description="Owning epic code.")
    parent_task_code: Optional[str] = Field(None, description="Optional parent task code.")
    estimated_effort: float = Field(..., description="Estimated effort quantity.")
    effort_unit: str = Field(..., description="Effort unit (HOURS, DAYS, STORY_POINTS).")
    order_index: int = Field(..., description="Ordering index.")

    @field_validator("code", "title", "description", "task_type", "priority", "epic_code", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class PlanDependencySnapshot(BaseModel):
    predecessor_task_code: str = Field(..., description="Predecessor task code.")
    successor_task_code: str = Field(..., description="Successor task code.")
    dependency_type: str = Field(..., description="Dependency type (BLOCKS, DEPENDS_ON, RELATED_TO).")
    description: str = Field(..., description="Dependency rationale.")

    @field_validator(
        "predecessor_task_code", "successor_task_code",
        "dependency_type", "description", mode="before",
    )
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class PlanRequirementMappingSnapshot(BaseModel):
    requirement_code: str = Field(..., description="Approved requirement code.")
    milestone_codes: List[str] = Field(default_factory=list, description="Milestone codes.")
    epic_codes: List[str] = Field(default_factory=list, description="Epic codes.")
    task_codes: List[str] = Field(default_factory=list, description="Task codes.")

    @field_validator("requirement_code", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class PlanArchitectureMappingSnapshot(BaseModel):
    task_code: str = Field(..., description="Task code mapping to architecture.")
    component_codes: List[str] = Field(default_factory=list, description="Component codes.")
    api_codes: List[str] = Field(default_factory=list, description="API codes.")
    data_entity_codes: List[str] = Field(default_factory=list, description="Data entity codes.")

    @field_validator("task_code", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class ProjectPlanSnapshot(BaseModel):
    """Approved project-plan snapshot with requirement/architecture mappings."""

    plan_id: str = Field(..., description="Plan identifier (code or UUID string).")
    plan_version: str = Field(..., description="Plan version.")
    title: str = Field(..., description="Plan title.")
    description: str = Field(..., description="Plan summary.")
    milestones: List[PlanMilestoneSnapshot] = Field(default_factory=list)
    epics: List[PlanEpicSnapshot] = Field(default_factory=list)
    tasks: List[PlanTaskSnapshot] = Field(default_factory=list)
    dependencies: List[PlanDependencySnapshot] = Field(default_factory=list)
    requirement_mappings: List[PlanRequirementMappingSnapshot] = Field(default_factory=list)
    architecture_mappings: List[PlanArchitectureMappingSnapshot] = Field(default_factory=list)

    @field_validator("plan_id", "plan_version", "title", "description", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)


class TemplateSnapshot(BaseModel):
    """Application template provenance/configuration needed for generation reasoning."""

    template_code: str = Field(..., description="Stable template code.")
    template_version: str = Field(..., description="Template version.")
    name: str = Field(..., description="Template name.")
    description: str = Field(..., description="Template description.")
    configuration: Optional[Dict[str, Any]] = Field(
        None,
        description="Inert structure configuration (must be secret-free).",
    )

    @field_validator("template_code", "template_version", "name", "description", mode="before")
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)

    @field_validator("configuration", mode="before")
    @classmethod
    def validate_configuration(cls, v: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if v is None:
            return None
        if not isinstance(v, dict):
            raise ValueError("Template configuration must be a JSON object (dict).")
        try:
            json.dumps(v)
        except (TypeError, ValueError) as exc:
            raise ValueError("Template configuration must be JSON-serializable.") from exc
        if gen_schema._contains_secret(v):
            raise ValueError(
                "Template configuration must not contain secrets such as API keys, "
                "passwords, tokens, or credentials."
            )
        return v


class TechnologyProfileSnapshot(BaseModel):
    """Technology profile provenance/configuration needed for generation reasoning."""

    technology_profile_code: str = Field(..., description="Stable technology profile code.")
    technology_profile_version: str = Field(..., description="Technology profile version.")
    name: str = Field(..., description="Technology profile name.")
    description: str = Field(..., description="Technology profile description.")
    configuration: Optional[Dict[str, Any]] = Field(
        None,
        description="Inert technology selections (must be secret-free).",
    )

    @field_validator(
        "technology_profile_code", "technology_profile_version",
        "name", "description", mode="before",
    )
    @classmethod
    def _clean_required_fields(cls, v: Any) -> str:
        return _clean_required_text(v)

    @field_validator("configuration", mode="before")
    @classmethod
    def validate_configuration(cls, v: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if v is None:
            return None
        if not isinstance(v, dict):
            raise ValueError("Technology profile configuration must be a JSON object (dict).")
        try:
            json.dumps(v)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Technology profile configuration must be JSON-serializable."
            ) from exc
        if gen_schema._contains_secret(v):
            raise ValueError(
                "Technology profile configuration must not contain secrets such as "
                "API keys, passwords, tokens, or credentials."
            )
        return v


class GenerationSpecificationInput(BaseModel):
    """
    Input contract for the GenerationSpecificationAgent.

    Carries structured, serializable snapshots of the approved sources the agent
    may reason about. The agent never receives ORM objects and never opens a
    database session.
    """

    project: ProjectContextSnapshot = Field(..., description="Approved project context.")
    requirements: List[RequirementSnapshot] = Field(
        ..., description="Approved requirements snapshot."
    )
    architecture: ArchitectureSnapshot = Field(
        ..., description="Approved architecture snapshot."
    )
    project_plan: ProjectPlanSnapshot = Field(
        ..., description="Approved project-plan snapshot."
    )
    template: TemplateSnapshot = Field(
        ..., description="Application template provenance/configuration."
    )
    technology_profile: TechnologyProfileSnapshot = Field(
        ..., description="Technology profile provenance/configuration."
    )
    user_request: str = Field(
        default="",
        max_length=2000,
        description="Optional explicit user generation request.",
    )


# =====================================================================
# 3. Prompt design
# =====================================================================

GENERATION_SPECIFICATION_PROMPT_VERSION = "1.0"

GENERATION_SPECIFICATION_SYSTEM_PROMPT = (
    "You are an AI software-generation planning analyst for DisasterForge.\n"
    "Your objective is to transform approved project sources into a single "
    "structured 'GenerationSpecification' JSON object that describes the "
    "application artifacts that SHOULD exist. You decide what should exist; a "
    "later deterministic scaffolding phase decides how those artifacts are "
    "safely materialized.\n\n"
    "CRITICAL RULES:\n"
    "1. Return structured JSON only. The response must conform exactly to the "
    "provided JSON response schema (the GenerationSpecification contract). Do "
    "not wrap the output in markdown code fences, do not add prose, and do not "
    "add fields that are not present in the schema.\n"
    "2. Source priority (highest to lowest):\n"
    "   1. Approved requirements\n"
    "   2. Approved architecture\n"
    "   3. Approved project plan\n"
    "   4. Application template\n"
    "   5. Technology profile\n"
    "   6. Explicit user request\n"
    "   Never invent requirements, components, entities, APIs, or tasks that "
    "contradict the approved source snapshots.\n"
    "3. You are NOT a code generator in this phase. Do NOT emit executable "
    "source code, shell scripts, install commands, or execution instructions. "
    "The specification is an inert description of what artifact should exist, "
    "where it belongs, what it represents, which module owns it, what it "
    "depends on, why it exists, and which approved source items justify it.\n"
    "4. For every artifact reason about:\n"
    "   - artifact code (stable, unique within the specification)\n"
    "   - path (relative, forward slashes, no traversal)\n"
    "   - artifact type (SOURCE, CONFIGURATION, DATABASE, API, TEST, "
    "DOCUMENTATION)\n"
    "   - description\n"
    "   - module (must reference a module code defined in this specification)\n"
    "   - language\n"
    "   - purpose\n"
    "   - dependencies (internal artifact codes and declarative external "
    "packages)\n"
    "   - traceability\n"
    "5. Prefer artifacts supported by the approved architecture and project "
    "plan. Do not create arbitrary files merely because they are common in a "
    "framework.\n"
    "6. The application template and technology profile are constraints:\n"
    "   - Template: supported application structure.\n"
    "   - Technology profile: supported frontend/backend/database/API "
    "technologies.\n"
    "   Do not propose technologies outside the supplied technology profile "
    "unless you explicitly identify an assumption. Never hardcode a specific "
    "technology stack into the specification.\n"
    "7. Traceability: every meaningful module/artifact should reference "
    "requirement codes, architecture component/API/data-entity codes, and "
    "project task codes wherever the source context supports it. ONLY use "
    "codes that are present in the supplied snapshots. Never fabricate or "
    "modify source codes.\n"
    "8. Dependencies must remain declarative. Internal artifact dependencies "
    "use 'source_artifact_code' -> 'target_artifact_code'. External packages "
    "carry a package name, optional version constraint, and ecosystem. Never "
    "produce 'pip install ...', 'npm install ...', 'apt install ...', shell "
    "commands, or post-install scripts.\n"
    "9. The specification is inert metadata. It must not contain executable "
    "content, secrets, credentials, absolute paths, or null bytes.\n"
    "10. Return ONLY JSON conforming exactly to the requested JSON response "
    "schema."
)


# =====================================================================
# 4. Output safety helpers
# =====================================================================

_EXECUTABLE_COMMAND_RE = re.compile(
    r"^\s*(?:pip|pip3|npm|npx|yarn|apt|apt-get|yum|dnf|brew|choco|gem|gems|"
    r"conda|poetry|go|rustup|cargo)\s+(?:install|add|update|upgrade|uninstall|"
    r"remove|run|exec|get)\b",
    re.IGNORECASE,
)

_SHELL_METACHARACTER_RE = re.compile(r"[;&|`]|\$\(")


def _looks_executable(text: Optional[str]) -> bool:
    """Return True if a string contains an executable install/run command or
    shell metacharacters."""
    if not text:
        return False
    if _SHELL_METACHARACTER_RE.search(text):
        return True
    return _EXECUTABLE_COMMAND_RE.search(text) is not None


def _is_declarative_package_name(name: str) -> bool:
    """Package names must be single tokens; whitespace implies a shell command
    such as 'pip install foo'."""
    if any(char.isspace() for char in name):
        return False
    if any(c in name for c in ";&|`"):
        return False
    if _SHELL_METACHARACTER_RE.search(name):
        return False
    return True


# =====================================================================
# 5. GenerationSpecificationAgent
# =====================================================================

class GenerationSpecificationAgent(
    BaseAgent[GenerationSpecificationInput, GenerationSpecification]
):
    """
    GenerationSpecificationAgent (version generation-specification-v1,
    prompt v1.0).

    Transforms approved source snapshots into a validated
    ``GenerationSpecification`` via the existing ``LLMProvider`` abstraction.
    """

    def __init__(self, provider: LLMProvider):
        identity = AgentIdentity(
            name="Generation Specification Agent",
            role="Generation Planner",
            description=(
                "Transforms approved requirements, architecture, project plan, "
                "application template, and technology profile into a validated "
                "generation specification describing artifacts that should exist."
            ),
        )
        super().__init__(identity)
        self.provider = provider
        self.agent_version = "generation-specification-v1"
        self.prompt_version = GENERATION_SPECIFICATION_PROMPT_VERSION

    # -----------------------------------------------------------------
    # Input safety
    # -----------------------------------------------------------------

    def _validate_input(self, input_data: GenerationSpecificationInput) -> None:
        if input_data is None:
            raise InvalidGenerationInput(
                "Generation input must not be None."
            )

        project = input_data.project
        if project is None or not project.project_name.strip():
            raise InvalidGenerationInput(
                "Generation requires existing project context with a non-empty "
                "project name."
            )

        if not input_data.requirements:
            raise InvalidGenerationInput(
                "Generation requires at least one approved requirement snapshot."
            )

        if input_data.architecture is None:
            raise InvalidGenerationInput(
                "Generation requires an approved architecture snapshot."
            )

        if input_data.project_plan is None:
            raise InvalidGenerationInput(
                "Generation requires an approved project-plan snapshot."
            )

        if input_data.template is None:
            raise InvalidGenerationInput(
                "Generation requires application template information."
            )
        if not input_data.template.template_code.strip() or not input_data.template.template_version.strip():
            raise InvalidGenerationInput(
                "Generation requires template code and version."
            )

        if input_data.technology_profile is None:
            raise InvalidGenerationInput(
                "Generation requires technology profile information."
            )
        if (
            not input_data.technology_profile.technology_profile_code.strip()
            or not input_data.technology_profile.technology_profile_version.strip()
        ):
            raise InvalidGenerationInput(
                "Generation requires technology profile code and version."
            )

        self._assert_no_secrets(input_data)

    def _assert_no_secrets(self, input_data: GenerationSpecificationInput) -> None:
        """Reject secret-looking configuration before it can reach the prompt."""
        if gen_schema._contains_secret(input_data.template.configuration):
            raise InvalidGenerationInput(
                "Application template configuration must not contain secrets."
            )
        if gen_schema._contains_secret(input_data.technology_profile.configuration):
            raise InvalidGenerationInput(
                "Technology profile configuration must not contain secrets."
            )

    # -----------------------------------------------------------------
    # Prompt construction
    # -----------------------------------------------------------------

    @staticmethod
    def _build_user_prompt(input_data: GenerationSpecificationInput) -> str:
        requirement_snapshot = json.dumps(
            [r.model_dump(mode="json") for r in input_data.requirements],
            indent=2,
        )
        architecture_snapshot = json.dumps(
            input_data.architecture.model_dump(mode="json"), indent=2
        )
        plan_snapshot = json.dumps(
            input_data.project_plan.model_dump(mode="json"), indent=2
        )
        template_snapshot = json.dumps(
            input_data.template.model_dump(mode="json", exclude_none=True), indent=2
        )
        profile_snapshot = json.dumps(
            input_data.technology_profile.model_dump(mode="json", exclude_none=True),
            indent=2,
        )

        return (
            f"Project Name: {input_data.project.project_name}\n"
            f"Project Description:\n{input_data.project.project_description}\n"
            f"Disaster Type: {input_data.project.disaster_type}\n\n"
            f"User Generation Request:\n"
            f"{input_data.user_request or '(none)'}\n\n"
            f"Approved Requirements Snapshot:\n{requirement_snapshot}\n\n"
            f"Approved Architecture Snapshot:\n{architecture_snapshot}\n\n"
            f"Approved Project Plan Snapshot:\n{plan_snapshot}\n\n"
            f"Application Template:\n{template_snapshot}\n\n"
            f"Technology Profile:\n{profile_snapshot}\n"
        )

    # -----------------------------------------------------------------
    # Main entry point
    # -----------------------------------------------------------------

    async def execute(
        self,
        input_data: GenerationSpecificationInput,
        context: Dict[str, Any] = None,
    ) -> GenerationSpecification:
        self._validate_input(input_data)

        system_instruction = GENERATION_SPECIFICATION_SYSTEM_PROMPT
        user_prompt = self._build_user_prompt(input_data)
        response_schema = GenerationSpecification.model_json_schema()

        start_time = time.perf_counter()
        try:
            raw_result = await self.provider.generate_structured(
                system_instruction=system_instruction,
                user_prompt=user_prompt,
                response_schema=response_schema,
            )
        except LLMProviderError as exc:
            raise GenerationProviderError(
                "LLM provider failed during generation specification analysis "
                f"(provider error: {exc.__class__.__name__}).",
            ) from exc

        latency_ms = int((time.perf_counter() - start_time) * 1000)

        structured = self._parse_output(raw_result)

        try:
            specification = GenerationSpecification.model_validate(structured)
        except (pydantic.ValidationError, GenerationSpecificationError) as exc:
            raise GenerationSpecificationValidationError(
                "Provider response violates the GenerationSpecification "
                f"contract: {exc.__class__.__name__}."
            ) from exc

        # Deterministic output safety: reject executable content and fabricated
        # source references before returning the specification.
        validate_context = {"input": input_data}
        is_safe = await self.validate_output(specification, validate_context)
        if not is_safe:
            raise GenerationSpecificationValidationError(
                "Provider response failed generation-agent output safety "
                "validation (executable content and/or fabricated source "
                "references)."
            )

        metadata = self._build_metadata(
            provider_metadata=self._extract_provider_metadata(raw_result),
            latency_ms=latency_ms,
        )
        specification.__dict__["_metadata"] = metadata

        return specification

    # -----------------------------------------------------------------
    # Output parsing / validation
    # -----------------------------------------------------------------

    @staticmethod
    def _extract_provider_metadata(raw_result: Any) -> Dict[str, Any]:
        if isinstance(raw_result, dict):
            metadata = raw_result.pop("_metadata", None)
            if isinstance(metadata, dict):
                return metadata
        return {}

    def _parse_output(self, raw_result: Any) -> Dict[str, Any]:
        if isinstance(raw_result, str):
            try:
                parsed = json.loads(raw_result)
            except (ValueError, TypeError) as exc:
                raise GenerationOutputParseError(
                    "Provider response is not valid structured JSON."
                ) from exc
            if not isinstance(parsed, dict):
                raise GenerationOutputParseError(
                    "Provider JSON response must be a JSON object."
                )
            return parsed

        if not isinstance(raw_result, dict):
            raise GenerationOutputParseError(
                "Provider response must be a JSON object (dict) conforming to "
                "the GenerationSpecification schema."
            )
        return raw_result

    def _build_metadata(
        self,
        provider_metadata: Dict[str, Any],
        latency_ms: int,
    ) -> Dict[str, Any]:
        provider_name = type(self.provider).__name__
        model_name = provider_metadata.get("model_name")
        if not model_name and hasattr(self.provider, "model"):
            model_name = getattr(self.provider, "model")

        metadata: Dict[str, Any] = {}
        if provider_metadata:
            metadata.update(provider_metadata)

        metadata["agent_type"] = self.identity.name
        metadata["agent_version"] = self.agent_version
        metadata["prompt_version"] = self.prompt_version
        metadata["provider"] = provider_name
        metadata["model"] = model_name
        metadata["model_provider"] = provider_metadata.get(
            "model_provider", provider_name
        )
        metadata["model_name"] = model_name
        metadata["latency_ms"] = latency_ms
        return metadata

    async def validate_output(
        self,
        output: GenerationSpecification,
        context: Dict[str, Any] = None,
    ) -> bool:
        """
        Deterministic post-validation:

          1. No executable/install commands in dependency or artifact metadata.
          2. When the source input is supplied, every traceability code must
             exist in the approved source snapshots (no fabricated references).
          3. When the source input is supplied, template and technology-profile
             provenance must match the approved source snapshots.
        """
        if output is None or not isinstance(output, GenerationSpecification):
            return False

        if not self._output_is_declarative(output):
            return False

        context = context or {}
        input_data = context.get("input")
        if input_data is not None:
            return (
                self._traceability_is_consistent(output, input_data)
                and self._provenance_is_consistent(output, input_data)
            )
        return True

    # -----------------------------------------------------------------
    # Output safety helpers
    # -----------------------------------------------------------------

    @staticmethod
    def _output_is_declarative(output: GenerationSpecification) -> bool:
        external_deps = output.external_dependencies or []
        for dep in external_deps:
            if not _is_declarative_package_name(dep.name):
                return False
            if _looks_executable(dep.version_constraint) or _looks_executable(dep.description):
                return False

        for artifact in output.artifacts:
            if _looks_executable(artifact.description) or _looks_executable(artifact.purpose):
                return False
            if artifact.language and _looks_executable(artifact.language):
                return False
            for dep in artifact.dependencies or []:
                if _looks_executable(dep.description):
                    return False

        for module in output.modules:
            if module.description and _looks_executable(module.description):
                return False

        return True

    @staticmethod
    def _collect_source_codes(input_data: GenerationSpecificationInput) -> Dict[str, set]:
        source: Dict[str, set] = {
            "requirement_codes": set(),
            "component_codes": set(),
            "api_codes": set(),
            "entity_codes": set(),
            "task_codes": set(),
        }
        for req in input_data.requirements:
            source["requirement_codes"].add(req.requirement_code)
        for comp in input_data.architecture.components:
            source["component_codes"].add(comp.component_code)
        for api in input_data.architecture.apis:
            source["api_codes"].add(api.api_code)
        for ent in input_data.architecture.data_entities:
            source["entity_codes"].add(ent.entity_code)
        for task in input_data.project_plan.tasks:
            source["task_codes"].add(task.code)
        return source

    @classmethod
    def _traceability_is_consistent(
        cls,
        output: GenerationSpecification,
        input_data: GenerationSpecificationInput,
    ) -> bool:
        source = cls._collect_source_codes(input_data)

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
                if code not in source["requirement_codes"]:
                    return False
            for code in (ref.architecture_component_codes or []):
                if code not in source["component_codes"]:
                    return False
            for code in (ref.architecture_api_codes or []):
                if code not in source["api_codes"]:
                    return False
            for code in (ref.architecture_data_entity_codes or []):
                if code not in source["entity_codes"]:
                    return False
            for code in (ref.task_codes or []):
                if code not in source["task_codes"]:
                    return False

        if output.project_plan_provenance is not None:
            for code in (output.project_plan_provenance.task_codes or []):
                if code not in source["task_codes"]:
                    return False

        return True

    @staticmethod
    def _provenance_is_consistent(
        output: GenerationSpecification,
        input_data: GenerationSpecificationInput,
    ) -> bool:
        """Template and technology-profile provenance must match the approved
        source template/profile codes and versions."""
        if output.template_provenance is not None:
            template = input_data.template
            if output.template_provenance.template_code != template.template_code:
                return False
            if output.template_provenance.template_version != template.template_version:
                return False

        if output.technology_profile_provenance is not None:
            profile = input_data.technology_profile
            if (
                output.technology_profile_provenance.technology_profile_code
                != profile.technology_profile_code
            ):
                return False
            if (
                output.technology_profile_provenance.technology_profile_version
                != profile.technology_profile_version
            ):
                return False

        return True