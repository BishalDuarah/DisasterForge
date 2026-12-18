"""
Sprint 5.6A — Application Generation Orchestration Layer (contracts only).

WHY THE ORCHESTRATOR EXISTS
---------------------------
Sprint 5.5 delivered every downstream stage needed to turn an approved
``GenerationSpecification`` into persisted, evaluated, deterministic
scaffolding. The missing piece is a higher-level coordination boundary that
eventually walks a single generation request through the complete pipeline::

    Approved Project Sources
        -> Generation Context
        -> Generation Specification Agent
        -> GenerationSpecification
        -> Validation
        -> Scaffolding
        -> Persistence
        -> Evaluation

This module introduces that boundary as ``ApplicationGenerationOrchestrator``
together with the explicit typed contracts it will own:

    * ``GenerationRequest``     - the user-level generation request,
    * ``GenerationContext``     - the authoritative source context,
    * ``OrchestrationResult``   - the typed pipeline outcome,
    * ``OrchestrationStage``    - the explicit stage lifecycle.

WHAT BELONGS TO THE ORCHESTRATOR
--------------------------------
The orchestrator owns:
  * the stage progression contract (CONTEXT -> SPECIFICATION -> VALIDATION ->
    SCAFFOLDING -> PERSISTENCE -> EVALUATION),
  * the ordered composition of its injected collaborators,
  * the request / context / result contracts.

WHAT IS DELEGATED (NOT DUPLICATED)
----------------------------------
The orchestrator must NOT reason over LLM providers, HTTP, the filesystem,
template rendering, manifest generation, DB reads/writes, or the semantic
rules already implemented in Sprint 5.5. Those responsibilities stay on the
existing services:

  * ``GenerationSpecificationAgent`` (ai-engine)  -> SPECIFICATION stage,
  * ``ApplicationGenerationService``              -> VALIDATION + PERSISTENCE,
  * ``ScaffoldingLifecycleService``               -> SCAFFOLDING + PERSISTENCE,
  * ``ScaffoldingEvaluator``                      -> EVALUATION.

SPRINT 5.6A/5.6C/5.6D/5.6E SCOPE
-------------------------------
The earlier Sprint 5.6 phases introduced the orchestration contracts and the
individual stage boundaries: ``orchestrate`` was a not-implemented boundary
until Sprint 5.6F.

SPRINT 5.6F SCOPE
-----------------
Sprint 5.6F connects the full ``orchestrate`` boundary. A single pipeline walk
composes the CONTEXT (5.6B), SPECIFICATION (5.6C), VALIDATION (5.6D),
SCAFFOLDING + PERSISTENCE (5.6E), and EVALUATION (5.6F) stages through the
injected collaborators in deterministic order::

    CONTEXT -> SPECIFICATION -> VALIDATION -> SCAFFOLDING -> PERSISTENCE
        -> EVALUATION

The gate for a non-passing VALIDATION result remains the orchestrator's own
``GenerationValidationGateError``, and every stage failure propagates
unchanged. The pure evaluator computes coverage and reproducibility over the
persisted artifact records; manifest destinations are derived from the
technology profile configuration carried by the assembled context, never read
from the filesystem, the database, or the network.

No instruments are introduced: no workflow engine, no event bus, no task
queue, and no background workers.
"""
from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Dict, Optional, Tuple

from pydantic import BaseModel, Field, field_validator

from ai_engine.agents.generation import (
    ArchitectureSnapshot,
    GenerationSpecificationAgent,
    GenerationSpecificationInput,
    ProjectContextSnapshot,
    ProjectPlanSnapshot,
    RequirementSnapshot,
    TechnologyProfileSnapshot,
    TemplateSnapshot,
)
from app.schemas.generation_specification import GenerationSpecification
from app.services.application_generation import ApplicationGenerationService
from app.services.scaffolding.filesystem import GeneratedFile
from app.services.scaffolding_evaluation import (
    ScaffoldingEvaluationResult,
    ScaffoldingEvaluator,
)
from app.services.scaffolding_lifecycle import (
    ScaffoldingLifecycleResult,
    ScaffoldingLifecycleService,
)
from app.services.generation_validator import (
    ArchitectureValidationContext,
    GenerationSpecificationValidator,
    ProjectPlanValidationContext,
    TechnologyProfileValidationContext,
    TemplateValidationContext,
    ValidationContext,
    ValidationResult,
    generation_specification_validator,
)

if TYPE_CHECKING:
    from app.services.generation_context import GenerationContextService


# =====================================================================
# Errors
# =====================================================================

class GenerationOrchestrationError(ValueError):
    """Base error for the application-generation orchestration layer."""


class OrchestrationNotImplementedError(GenerationOrchestrationError):
    """Historical marker for the pre-5.6F not-implemented orchestration
    boundary.

    Retained for backward compatibility with early Sprint 5.6 tests and
    callers; the full ``orchestrate`` pipeline has been connected since
    Sprint 5.6F and this error is no longer raised by the boundary.
    """


class GenerationValidationGateError(GenerationOrchestrationError):
    """Raised when the SCAFFOLDING stage receives a non-passing VALIDATION
    result (``ValidationResult.valid`` is ``False`` or the result is absent).

    The gate is the orchestrator's own validation check: when it raises,
    nothing is scaffolded and nothing is persisted - the lifecycle is never
    invoked. The deterministic validator errors are preserved on ``errors``.
    """

    def __init__(self, validation: Optional[ValidationResult] = None) -> None:
        self.validation = validation
        self.errors: Tuple[str, ...] = (
            tuple(validation.errors) if validation is not None else ()
        )
        detail = "; ".join(self.errors) if self.errors else "validation did not pass"
        super().__init__(
            "Cannot scaffold an invalid generation specification: " + detail
        )


# =====================================================================
# Orchestration stages
# =====================================================================

class OrchestrationStage(enum.Enum):
    """Explicit, deterministic, serializable pipeline stages.

    Enum iteration order is definition order and is stable across processes,
    so the stage progression is fully deterministic.
    """

    CONTEXT = "CONTEXT"
    SPECIFICATION = "SPECIFICATION"
    VALIDATION = "VALIDATION"
    SCAFFOLDING = "SCAFFOLDING"
    PERSISTENCE = "PERSISTENCE"
    EVALUATION = "EVALUATION"

    @classmethod
    def ordered(cls) -> Tuple["OrchestrationStage", ...]:
        """All stages in pipeline order (deterministic)."""
        return tuple(cls)

    @classmethod
    def from_value(cls, value: str) -> Optional["OrchestrationStage"]:
        """Resolve a stage from its string value, or None when unknown."""
        for stage in cls:
            if stage.value == value:
                return stage
        return None


# =====================================================================
# Generation request (user-level entry contract)
# =====================================================================

class GenerationRequest(BaseModel):
    """User-level generation request.

    Carries the identifiers needed to locate a generation's approved sources
    and the workspace root where scaffolding will eventually occur. The
    orchestrator never resolves, opens, or writes to the workspace itself.

    This contract carries no API keys, no credentials, and no raw provider
    configuration.
    """

    project_id: uuid.UUID = Field(
        ...,
        description="Owning project identifier.",
    )
    generation_id: Optional[uuid.UUID] = Field(
        None,
        description="Server-pre-allocated generation identifier. When present "
        "the SCAFFOLDING stage persists exactly this id so the workspace "
        "directory suffix matches the persisted record (Sprint 6.5 workspace "
        "recoverability).",
    )
    source_plan_id: uuid.UUID = Field(
        ...,
        description="Approved source ProjectPlan identifier.",
    )
    template_id: uuid.UUID = Field(
        ...,
        description="Selected ApplicationTemplate identifier.",
    )
    technology_profile_id: uuid.UUID = Field(
        ...,
        description="Selected TechnologyProfile identifier.",
    )
    workspace_root: str = Field(
        ...,
        min_length=1,
        description="Workspace root where scaffolding will eventually occur "
        "(path string; never resolved by the orchestrator).",
    )
    user_request: str = Field(
        default="",
        max_length=2000,
        description="Optional explicit user generation request.",
    )
    created_by: Optional[uuid.UUID] = Field(
        None,
        description="Optional creator/user identity for auditability.",
    )

    @field_validator("workspace_root")
    @classmethod
    def _require_workspace_root(cls, v: str) -> str:
        v = (v or "").strip()
        if not v:
            raise ValueError(
                "workspace_root must not be empty or whitespace-only."
            )
        return v

    @field_validator("user_request")
    @classmethod
    def _strip_user_request(cls, v: str) -> str:
        return (v or "").strip()


# =====================================================================
# Generation context (authoritative source boundary)
# =====================================================================

class GenerationContext(BaseModel):
    """Authoritative, deterministic boundary for the source information a
    generation will eventually be assembled from (Sprint 5.6B loads and
    snapshots these categories from the database).

    The context reuses the existing ai-engine snapshot schemas so no
    source-category contract is re-invented, and it is directly adaptable to
    ``GenerationSpecificationInput`` for the generation-specification agent.
    """

    project: ProjectContextSnapshot
    requirements: list[RequirementSnapshot]
    architecture: ArchitectureSnapshot
    project_plan: ProjectPlanSnapshot
    template: TemplateSnapshot
    technology_profile: TechnologyProfileSnapshot
    user_request: str = Field(default="", max_length=2000)

    def to_agent_input(self) -> GenerationSpecificationInput:
        """Adapt this context to the agent's input contract (SPECIFICATION
        stage boundary). Pure, deterministic, DB-free."""
        return GenerationSpecificationInput(
            project=self.project,
            requirements=self.requirements,
            architecture=self.architecture,
            project_plan=self.project_plan,
            template=self.template,
            technology_profile=self.technology_profile,
            user_request=self.user_request,
        )


# =====================================================================
# Orchestration result (typed pipeline outcome)
# =====================================================================

@dataclass(frozen=True)
class OrchestrationResult:
    """Typed, deterministic outcome of a future orchestrated pipeline run.

    Composes the existing result models instead of duplicating them:
      * ``specification`` -> validated ``GenerationSpecification``,
      * ``scaffolding``   -> ``ScaffoldingLifecycleResult`` (generation /
        application ids, artifact records),
      * ``evaluation``    -> ``ScaffoldingEvaluationResult`` (pure metrics).

    ``stage`` tracks the last orchestration stage reached and ``status`` the
    overall status; both are deterministic.
    """

    status: str = "PENDING"
    stage: Optional[OrchestrationStage] = None
    generation_id: Optional[str] = None
    specification: Optional[GenerationSpecification] = None
    scaffolding: Optional[ScaffoldingLifecycleResult] = None
    evaluation: Optional[ScaffoldingEvaluationResult] = None
    errors: Tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> Dict[str, Any]:
        """Deterministic, JSON-serializable projection of the result."""
        return {
            "status": self.status,
            "stage": self.stage.value if self.stage is not None else None,
            "generation_id": self.generation_id,
            "specification": (
                self.specification.model_dump(mode="json")
                if self.specification is not None
                else None
            ),
            "scaffolding": (
                self.scaffolding.as_dict()
                if self.scaffolding is not None
                else None
            ),
            "evaluation": (
                self.evaluation.as_dict()
                if self.evaluation is not None
                else None
            ),
            "errors": list(self.errors),
        }


# =====================================================================
# Context conversion (VALIDATION stage boundary)
# =====================================================================

def to_validation_context(context: GenerationContext) -> ValidationContext:
    """Project the Sprint 5.6B authoritative ``GenerationContext`` onto the
    existing Sprint 5.4A semantic ``ValidationContext`` contract.

    Pure, deterministic, ORM-free conversion of the source categories. The
    context is assembled ONLY from approved/active sources by
    ``GenerationContextService``, so the projected provenance statuses are
    fixed (architecture and project plan are APPROVED; template and
    technology profile are ACTIVE) instead of being re-read from the
    database. No semantic rules live in this conversion.
    """
    try:
        plan_version: Any = int(context.project_plan.plan_version)
    except (TypeError, ValueError):
        plan_version = context.project_plan.plan_version

    return ValidationContext(
        project_id=context.project.project_id,
        approved_requirement_codes=frozenset(
            requirement.requirement_code
            for requirement in context.requirements
        ),
        architecture=ArchitectureValidationContext(
            architecture_id=context.architecture.architecture_id,
            version=context.architecture.version,
            status="APPROVED",
            component_codes=frozenset(
                component.component_code
                for component in context.architecture.components
            ),
            api_codes=frozenset(
                api.api_code for api in context.architecture.apis
            ),
            data_entity_codes=frozenset(
                entity.entity_code
                for entity in context.architecture.data_entities
            ),
        ),
        project_plan=ProjectPlanValidationContext(
            plan_id=context.project_plan.plan_id,
            version=plan_version,
            status="APPROVED",
            task_codes=frozenset(
                task.code for task in context.project_plan.tasks
            ),
        ),
        template=TemplateValidationContext(
            code=context.template.template_code,
            version=context.template.template_version,
            status="ACTIVE",
            configuration=context.template.configuration or {},
        ),
        technology_profile=TechnologyProfileValidationContext(
            code=context.technology_profile.technology_profile_code,
            version=context.technology_profile.technology_profile_version,
            status="ACTIVE",
            configuration=context.technology_profile.configuration or {},
        ),
    )


# =====================================================================
# ApplicationGenerationOrchestrator
# =====================================================================

class ApplicationGenerationOrchestrator:
    """Higher-level coordination boundary for the application generation
    pipeline.

    The orchestrator owns the stage progression contract and composes four
    injected collaborators. It performs NO generation logic itself: no LLM
    provider calls, no filesystem access, no template rendering, no manifest
    generation, no SQL, and no event/task/queue infrastructure. Every
    downstream responsibility remains with the injected Sprint 5.5 services.

    Sprint 5.6A/5.6C/5.6D/5.6E introduced the stage boundaries and the
    injected collaborators. Sprint 5.6F connects ``orchestrate`` end-to-end:
    it composes the CONTEXT stage through ``GenerationContextService`` and
    the SPECIFICATION, VALIDATION, SCAFFOLDING + PERSISTENCE, and EVALUATION
    stages through the four dependency boundaries.
    """

    def __init__(
        self,
        *,
        specification_agent: GenerationSpecificationAgent,
        generation_service: ApplicationGenerationService,
        scaffolding_service: ScaffoldingLifecycleService,
        scaffolding_evaluator: ScaffoldingEvaluator,
        specification_validator: Optional[
            GenerationSpecificationValidator
        ] = None,
        context_service: Optional["GenerationContextService"] = None,
    ) -> None:
        self.specification_agent = specification_agent
        self.generation_service = generation_service
        self.scaffolding_service = scaffolding_service
        self.scaffolding_evaluator = scaffolding_evaluator
        self.specification_validator = (
            specification_validator or generation_specification_validator
        )
        if context_service is None:
            # Lazy import keeps the orchestrator free of top-level imports
            # from ``generation_context`` (which itself imports this module).
            from app.services.generation_context import (
                generation_context_service,
            )

            context_service = generation_context_service
        self.context_service = context_service

    @property
    def collaborators(self) -> Tuple[Any, ...]:
        """The ordered dependency boundaries of the orchestrator."""
        return (
            self.specification_agent,
            self.generation_service,
            self.scaffolding_service,
            self.scaffolding_evaluator,
        )

    # -----------------------------------------------------------------
    # Stage progression contract (deterministic)
    # -----------------------------------------------------------------

    @staticmethod
    def initial_stage() -> OrchestrationStage:
        return OrchestrationStage.CONTEXT

    @staticmethod
    def terminal_stage() -> OrchestrationStage:
        return OrchestrationStage.EVALUATION

    @classmethod
    def is_terminal(cls, stage: OrchestrationStage) -> bool:
        return stage == cls.terminal_stage()

    @classmethod
    def stage_after(
        cls, stage: OrchestrationStage
    ) -> Optional[OrchestrationStage]:
        """Return the next pipeline stage, or None when ``stage`` is last."""
        ordered = OrchestrationStage.ordered()
        try:
            index = ordered.index(stage)
        except ValueError:
            return None
        if index + 1 >= len(ordered):
            return None
        return ordered[index + 1]

    # -----------------------------------------------------------------
    # Pipeline boundary (Sprint 5.6F: fully connected)
    # -----------------------------------------------------------------

    async def orchestrate(
        self,
        db: Any,
        *,
        request: GenerationRequest,
        engine: Any,
    ) -> OrchestrationResult:
        """Run the end-to-end application generation pipeline.

        Walks the deterministic stage progression through the injected
        collaborators:

          CONTEXT       -> ``context_service.assemble``      (Sprint 5.6B)
          SPECIFICATION -> ``generate_specification``        (Sprint 5.6C)
          VALIDATION    -> ``validate_specification``        (Sprint 5.6D)
          SCAFFOLDING   -> ``scaffold_generation``           (Sprint 5.6E)
          PERSISTENCE   -> (inside the lifecycle)            (Sprint 5.5E)
          EVALUATION    -> ``evaluate_scaffolding``          (Sprint 5.6F)

        The VALIDATION gate raises ``GenerationValidationGateError`` when the
        generated specification does not pass, so nothing is scaffolded or
        persisted. Every stage failure propagates unchanged - a failed run is
        never converted into a fake success result.
        """
        context = await self.context_service.assemble(db, request)
        specification = await self.generate_specification(context)
        validation = await self.validate_specification(specification, context)
        scaffolding = await self.scaffold_generation(
            db,
            request=request,
            specification=specification,
            validation=validation,
            engine=engine,
        )
        evaluation = self.evaluate_scaffolding(
            specification=specification,
            scaffolding=scaffolding,
            context=context,
        )
        return OrchestrationResult(
            status="SUCCESS",
            stage=OrchestrationStage.EVALUATION,
            generation_id=scaffolding.generation_id,
            specification=specification,
            scaffolding=scaffolding,
            evaluation=evaluation,
            errors=(),
        )

    # -----------------------------------------------------------------
    # SPECIFICATION stage (Sprint 5.6C)
    # -----------------------------------------------------------------

    async def generate_specification(
        self,
        context: GenerationContext,
    ) -> GenerationSpecification:
        """Run the SPECIFICATION stage for an already assembled context.

        Receives the authoritative ``GenerationContext`` produced by
        ``GenerationContextService`` (Sprint 5.6B), adapts it to the existing
        agent input contract through ``GenerationContext.to_agent_input()``,
        and delegates to the injected ``GenerationSpecificationAgent``.

        Delegation boundary: the specification agent owns prompt construction,
        provider calls, response parsing, and Pydantic specification
        validation. This method performs NO reasoning over providers, semantic
        validators, the scaffolder, persistence, or the filesystem, and it
        never reconstructs the agent input manually.

        Failure semantics: agent/LLM failures propagate unchanged to the
        caller; a failed generation is never converted into a fake
        ``GenerationSpecification``.
        """
        agent_input = context.to_agent_input()
        return await self.specification_agent.execute(agent_input)

    # -----------------------------------------------------------------
    # VALIDATION stage (Sprint 5.6D)
    # -----------------------------------------------------------------

    async def validate_specification(
        self,
        specification: GenerationSpecification,
        context: GenerationContext,
    ) -> ValidationResult:
        """Run the VALIDATION stage for an already generated in-memory
        specification and its authoritative source context.

        Receives the structured ``GenerationSpecification`` produced by
        ``generate_specification`` (Sprint 5.6C) together with the same
        ``GenerationContext`` (Sprint 5.6B) it was generated from, projects
        the context through ``to_validation_context``, and delegates semantic
        validation to the injected ``GenerationSpecificationValidator``
        (Sprint 5.4A).

        Delegation boundary: the validator owns every semantic rule
        (provenance alignment, traceability, dependency graph, template and
        profile compatibility, secret safety, readiness). This method
        performs NO duplicate validation logic, NO database reads, and NO
        source-context re-selection; it never mutates the specification and
        never suppresses validator exceptions.

        Failure semantics: a semantically invalid specification is returned
        as ``ValidationResult(valid=False)`` carrying the validator errors;
        validator/infrastructure exceptions propagate unchanged.
        """
        validation_context = to_validation_context(context)
        return self.specification_validator.validate(
            specification, validation_context
        )

    # -----------------------------------------------------------------
    # SCAFFOLDING + PERSISTENCE stage (Sprint 5.6E)
    # -----------------------------------------------------------------

    async def scaffold_generation(
        self,
        db: Any,
        *,
        request: GenerationRequest,
        specification: GenerationSpecification,
        validation: ValidationResult,
        engine: Any,
    ) -> ScaffoldingLifecycleResult:
        """Run the SCAFFOLDING + PERSISTENCE stage for a verified generation.

        Receives the user-level ``GenerationRequest``, the structured
        ``GenerationSpecification`` produced by the SPECIFICATION stage
        (Sprint 5.6C) and passed by the VALIDATION stage (Sprint 5.6D), the
        ``ValidationResult`` returned by that stage, and an injected
        deterministic scaffolding engine.

        Validation gate: when ``validation`` is absent or ``validation.valid``
        is ``False``, ``GenerationValidationGateError`` is raised and NO files
        are scaffolded, NO generation record is created, and NO lifecycle call
        is made.

        Delegation boundary: the injected ``ScaffoldingLifecycleService`` owns
        the full RUNNING -> GENERATED pipeline (the generation record, the
        owning application, the deterministic workspace scaffolding, and the
        module/artifact persistence). This method only forwards the request's
        selection/provenance IDs and the deterministic agent/prompt metadata
        derived from the injected SPECIFICATION agent. It performs NO
        filesystem writes, NO direct use of the engine, the safe-writer, the
        workspace assembler, the template renderer, or the manifest generator,
        NO repository calls, NO agent calls, and NO evaluation.

        Failure semantics: lifecycle errors (``GenerationSpecificationUnacceptableError``,
        ``ExistingArtifactError``, scaffold or database failures) propagate
        unchanged; the lifecycle records a FAILED generation where
        appropriate before re-raising.
        """
        if validation is None or not validation.valid:
            raise GenerationValidationGateError(validation)

        metadata = self._specification_agent_metadata()
        return await self.scaffolding_service.generate(
            db,
            project_id=request.project_id,
            generation_id=request.generation_id,
            specification=specification,
            workspace_root=request.workspace_root,
            engine=engine,
            source_plan_id=request.source_plan_id,
            template_id=request.template_id,
            technology_profile_id=request.technology_profile_id,
            agent_type=metadata["agent_type"],
            agent_version=metadata["agent_version"],
            prompt_version=metadata["prompt_version"],
            provider=metadata["provider"],
            model=metadata["model"],
            user_request=request.user_request,
            created_by=request.created_by,
        )

    def _specification_agent_metadata(self) -> Dict[str, str]:
        """Deterministic persistence metadata derived from the injected
        SPECIFICATION-stage agent (Sprint 5.6C).

        ``agent_type`` is the agent's identity name when present, otherwise
        its class name; ``provider`` is the injected provider class name and
        ``model`` the provider's declared model when it declares one. All
        values are plain strings derived from the already-injected
        collaborator - nothing is read from the database or the filesystem.
        """
        agent = self.specification_agent
        provider = getattr(agent, "provider", None)
        identity = getattr(agent, "identity", None)
        agent_type = getattr(identity, "name", None) or type(agent).__name__
        model = ""
        if provider is not None:
            model = getattr(provider, "model", "") or ""
        return {
            "agent_type": agent_type,
            "agent_version": getattr(agent, "agent_version", "") or "",
            "prompt_version": getattr(agent, "prompt_version", "") or "",
            "provider": type(provider).__name__ if provider is not None else "",
            "model": model,
        }

    # -----------------------------------------------------------------
    # EVALUATION stage (Sprint 5.6F)
    # -----------------------------------------------------------------

    def evaluate_scaffolding(
        self,
        *,
        specification: GenerationSpecification,
        scaffolding: ScaffoldingLifecycleResult,
        context: GenerationContext,
    ) -> ScaffoldingEvaluationResult:
        """Run the EVALUATION stage over a completed lifecycle run.

        Projects the deterministic persisted-artifact records onto the
        evaluator's ``GeneratedFile`` value type and delegates the pure
        coverage/reproducibility computation to the injected
        ``ScaffoldingEvaluator`` (Sprint 5.5F). Manifest destinations are
        derived from the technology profile configuration carried by the
        assembled context. Nothing is read from the filesystem, the database,
        or the network; the specification is never mutated.
        """
        files = tuple(
            GeneratedFile(
                path=record.path,
                size=record.size,
                content_hash=record.sha256,
            )
            for record in scaffolding.artifacts
        )
        return self.scaffolding_evaluator.evaluate(
            specification=specification,
            files=files,
            reproducible=True,
            manifest_paths=self._manifest_paths(context),
        )

    @staticmethod
    def _manifest_paths(context: GenerationContext) -> Tuple[str, ...]:
        """Workspace-relative manifest destinations declared by the context's
        technology profile configuration.

        Derived purely from the already-assembled context - the paths are
        never resolved, read, or written here.
        """
        configuration = context.technology_profile.configuration or {}
        manifest = configuration.get("manifest") or {}
        path = manifest.get("path")
        if not isinstance(path, str) or not path:
            return ()
        return (path,)