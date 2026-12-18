"""
Sprint 6.2 — Application Generation Coordinator.

A thin application-service boundary between the HTTP adapter (``app.api.routes.
applications``) and the existing internal ``ApplicationGenerationOrchestrator``
pipeline (Sprint 5.6F).

WHY THE COORDINATOR EXISTS
--------------------------
The orchestrator's ``orchestrate`` boundary is deliberately server-internal:
it requires an internal ``GenerationRequest`` carrying a server-side
``workspace_root`` and exposes typed pipeline outcome objects, none of which
are public API contracts. The coordinator:

  1. allocates a deterministic, server-controlled workspace for the project,
  2. maps the public ``ApplicationGenerationRequest`` onto the internal
     ``GenerationRequest``,
  3. composes the deterministic route-level engine (``ScaffoldingEngine`` with
     ``StaticTextRenderer``) and the real orchestrator (resolved lazily so no
     LLM provider is ever constructed at import time),
  4. reads back the persisted, project-scoped outcome records and assembles the
     public ``ApplicationGenerateResponse``.

BOUNDARIES
----------
  * This module performs NO HTTP logic and raises no ``HTTPException``. Error
    mapping (status code + safe detail) belongs to the route.
  * The coordinator is a service-layer component: it may use repositories, but
    the route must never reach repositories directly.
  * The client never supplies a workspace; ``GenerationWorkspaceAllocator``
    owns filesystem placement and neither schemas nor responses ever expose it.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.repositories.application import ApplicationRepository
from app.repositories.application_generation import ApplicationGenerationRepository
from app.schemas.application_generation import (
    ApplicationArtifactResponse,
    ApplicationGenerateResponse,
    ApplicationGenerationEvaluationResponse,
    ApplicationGenerationRequest,
    ApplicationGenerationResponse,
    ApplicationModuleResponse,
    ApplicationSummaryResponse,
    GenerationSpecificationSummaryResponse,
)
from app.schemas.generation_specification import GenerationSpecification
from app.services.generation_orchestrator import (
    ApplicationGenerationOrchestrator,
    GenerationRequest,
    OrchestrationResult,
)
from app.services.scaffolding.engine import ScaffoldingEngine, StaticTextRenderer
from app.services.scaffolding_evaluation import ScaffoldingEvaluationResult
from app.services.scaffolding_lifecycle import ScaffoldingLifecycleService


# =====================================================================
# Errors
# =====================================================================

class ApplicationGenerationCoordinatorError(RuntimeError):
    """Base error for the application-generation HTTP coordinator."""


class GenerationResponseAssemblyError(ApplicationGenerationCoordinatorError):
    """Raised when the persisted pipeline outcome cannot be assembled into a
    public ``ApplicationGenerateResponse``."""


# =====================================================================
# Workspace allocation (server-controlled filesystem placement)
# =====================================================================

class GenerationWorkspaceAllocator:
    """Allocates a deterministic per-generation workspace path.

    Paths follow the shape ``{WORKSPACE_ROOT}/project-{project_id}/
    generation-{generation_id}`` per the Sprint 6.0 architecture decision
    (``docs/sprint-6-architecture-review.md`` §11.3), so the workspace is
    recoverable from the persisted generation identifier alone and the root
    is always server-controlled (never client-controlled).

    Sprint 6.5 compatibility: when ``generation_id`` is supplied it MUST be
    the identifier that will be persisted for that generation (the
    coordinator pre-generates it and threads it through the pipeline), so a
    later read can resolve the same workspace. When it is omitted, a fresh
    ``uuid.uuid4()`` suffix is used (historical behaviour).
    """

    def __init__(self, root: Optional[str] = None) -> None:
        self._root = root

    @staticmethod
    def resolve_root(root: Optional[str]) -> Path:
        return Path(root or settings.WORKSPACE_ROOT)

    def allocate(
        self,
        project_id: uuid.UUID,
        generation_id: Optional[uuid.UUID] = None,
    ) -> Path:
        suffix = generation_id or uuid.uuid4()
        return (
            self.resolve_root(self._root)
            / f"project-{project_id}"
            / f"generation-{suffix}"
        )


# =====================================================================
# Provider / pipeline factories (lazily resolved)
# =====================================================================

def get_llm_provider() -> Any:
    """Resolve the current ``LLMProvider`` from ``settings`` at request time.

    Deliberately resolved lazily (never at import) so tests can flip
    ``settings.LLM_PROVIDER = "mock"`` after importing the application
    without constructing a real provider.
    """
    from ai_engine.providers.base import LLMProvider
    from ai_engine.providers.gemini import GeminiProvider
    from ai_engine.providers.mock import MockProvider

    if settings.LLM_PROVIDER == "mock":
        return MockProvider()
    if settings.LLM_PROVIDER == "gemini":
        return GeminiProvider(
            api_key=settings.LLM_API_KEY,
            model=settings.LLM_MODEL,
            timeout_seconds=60.0,
        )
    raise ValueError(f"Unsupported LLM provider: {settings.LLM_PROVIDER}")


def build_application_generation_orchestrator() -> ApplicationGenerationOrchestrator:
    """Build the real orchestrator for a request.

    Composes the existing Sprint 5.5/5.6 services and a fresh generation-spec
    agent bound to the lazily resolved provider.
    """
    from ai_engine.agents.generation import GenerationSpecificationAgent
    from app.services.application_generation import application_generation_service
    from app.services.scaffolding_evaluation import scaffolding_evaluator
    from app.services.scaffolding_lifecycle import scaffolding_lifecycle_service

    return ApplicationGenerationOrchestrator(
        specification_agent=GenerationSpecificationAgent(get_llm_provider()),
        generation_service=application_generation_service,
        scaffolding_service=scaffolding_lifecycle_service,
        scaffolding_evaluator=scaffolding_evaluator,
    )


def default_generation_engine() -> ScaffoldingEngine:
    """Deterministic route-level scaffolding engine (no template rendering)."""
    return ScaffoldingEngine(StaticTextRenderer())


# =====================================================================
# Coordinator
# =====================================================================

class ApplicationGenerationCoordinator:
    """Thin service boundary adapting public requests to the orchestrator."""

    def __init__(
        self,
        *,
        orchestrator: Optional[ApplicationGenerationOrchestrator] = None,
        engine: Optional[ScaffoldingEngine] = None,
        workspace_allocator: Optional[GenerationWorkspaceAllocator] = None,
        application_repository: Optional[ApplicationRepository] = None,
        application_generation_repository: Optional[
            ApplicationGenerationRepository
        ] = None,
    ) -> None:
        self._orchestrator = orchestrator
        self._engine = engine
        self._workspace_allocator = (
            workspace_allocator or GenerationWorkspaceAllocator()
        )
        self._application_repository = (
            application_repository or ApplicationRepository()
        )
        self._application_generation_repository = (
            application_generation_repository
            or ApplicationGenerationRepository()
        )

    @property
    def orchestrator(self) -> ApplicationGenerationOrchestrator:
        if self._orchestrator is None:
            self._orchestrator = build_application_generation_orchestrator()
        return self._orchestrator

    @property
    def engine(self) -> ScaffoldingEngine:
        if self._engine is None:
            self._engine = default_generation_engine()
        return self._engine

    @property
    def workspace_allocator(self) -> GenerationWorkspaceAllocator:
        return self._workspace_allocator

    # -----------------------------------------------------------------
    # Public boundary
    # -----------------------------------------------------------------

    async def generate(
        self,
        db: AsyncSession,
        *,
        project_id: uuid.UUID,
        request: ApplicationGenerationRequest,
        created_by: Optional[uuid.UUID] = None,
    ) -> ApplicationGenerateResponse:
        """Run the orchestrated pipeline for a public request and assemble the
        public response.

        Domain/precondition errors propagate unchanged so the route can map
        them to safe HTTP responses. Infrastructure assembly failures raise
        ``GenerationResponseAssemblyError``.

        The generation identifier is pre-generated here (never by the client)
        so the persisted ``ApplicationGeneration.id`` equals the workspace
        directory suffix: the workspace becomes recoverable from persisted
        identity, which the Sprint 6.5 artifact-inspection read depends on.
        """
        generation_id = uuid.uuid4()
        workspace = self._workspace_allocator.allocate(
            project_id, generation_id=generation_id
        )

        internal_request = GenerationRequest(
            generation_id=generation_id,
            project_id=project_id,
            source_plan_id=request.source_plan_id,
            template_id=request.template_id,
            technology_profile_id=request.technology_profile_id,
            workspace_root=str(workspace),
            user_request=request.user_request,
            created_by=created_by,
        )

        result = await self.orchestrator.orchestrate(
            db,
            request=internal_request,
            engine=self.engine,
        )

        return await self._assemble_response(
            db,
            project_id=project_id,
            result=result,
            created_by=created_by,
        )

    # -----------------------------------------------------------------
    # Response assembly (project-scoped read-back)
    # -----------------------------------------------------------------

    async def _assemble_response(
        self,
        db: AsyncSession,
        *,
        project_id: uuid.UUID,
        result: OrchestrationResult,
        created_by: Optional[uuid.UUID],
    ) -> ApplicationGenerateResponse:
        scaffolding = result.scaffolding
        if scaffolding is None:
            raise GenerationResponseAssemblyError(
                "The generation pipeline did not produce a scaffolding outcome."
            )

        application_id = uuid.UUID(scaffolding.application_id)
        generation_id = uuid.UUID(scaffolding.generation_id)

        application = await self._application_repository.get_by_id(
            db, project_id, application_id
        )
        if application is None:
            raise GenerationResponseAssemblyError(
                "The generated application record could not be read back."
            )

        generation = await self._application_generation_repository.get_by_id(
            db, project_id, generation_id
        )
        if generation is None:
            raise GenerationResponseAssemblyError(
                "The generated audit record could not be read back."
            )

        modules = await self._application_repository.list_modules_by_application(
            db, application_id
        )
        artifacts = await self._application_repository.list_artifacts_by_generation(
            db, project_id, generation_id
        )

        return ApplicationGenerateResponse(
            application=ApplicationSummaryResponse.model_validate(application),
            generation=ApplicationGenerationResponse.model_validate(generation),
            specification_summary=self._specification_summary(result.specification),
            modules=[
                ApplicationModuleResponse.model_validate(module)
                for module in modules
            ],
            artifacts=[
                ApplicationArtifactResponse.model_validate(artifact)
                for artifact in artifacts
            ],
            evaluation=self._evaluation_response(result.evaluation),
        )

    # -----------------------------------------------------------------
    # Pure projections
    # -----------------------------------------------------------------

    @staticmethod
    def _specification_summary(
        specification: Optional[GenerationSpecification],
    ) -> Optional[GenerationSpecificationSummaryResponse]:
        if specification is None:
            return None
        application = specification.application
        traceability = specification.traceability
        return GenerationSpecificationSummaryResponse(
            schema_version=specification.schema_version,
            application_name=application.name if application is not None else None,
            application_code=application.code if application is not None else None,
            module_count=len(specification.modules or []),
            artifact_count=len(specification.artifacts or []),
            external_dependency_count=len(
                specification.external_dependencies or []
            ),
            has_traceability=traceability is not None,
        )

    @staticmethod
    def _evaluation_response(
        evaluation: Optional[ScaffoldingEvaluationResult],
    ) -> Optional[ApplicationGenerationEvaluationResponse]:
        if evaluation is None:
            return None
        return ApplicationGenerationEvaluationResponse(**evaluation.as_dict())


# =====================================================================
# Module-level singleton (constructed without building providers/agents)
# =====================================================================

application_generation_coordinator = ApplicationGenerationCoordinator()