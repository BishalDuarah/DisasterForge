"""
Sprint 6.3 — Application / Generation read service.

Project-scoped, read-only service providing HTTP DTOs for persisted
application-generation data.

This module is purely computational and READ-ONLY:

  - It NEVER mutates the specification, any database record, or the filesystem.
  - It NEVER calls the LLM, network, or package manager.
  - It NEVER touches physical workspace contents.

**Evaluation persistence decision:**

Scaffolding evaluation (``ScaffoldingEvaluationResult``, Sprint 5.5F) is
NON-PERSISTED: it is computed deterministically during orchestration only and
was included transiently in the Sprint 6.2 generation response.  The read DTO
intentionally has no ``evaluation`` field, reads never recompute it, and no new
persistence model is introduced solely to serve it.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.application import ApplicationRepository
from app.repositories.application_generation import ApplicationGenerationRepository
from app.schemas.application_generation import (
    ApplicationArtifactResponse,
    ApplicationGenerationDetailResponse,
    ApplicationGenerationResponse,
    ApplicationGenerationSummaryResponse,
    ApplicationModuleResponse,
    ApplicationSummaryResponse,
    GenerationSpecificationSummaryResponse,
)
from app.schemas.generation_specification import (
    GenerationSpecification,
    GenerationSpecificationError,
)
from app.services.application_generation_coordinator import (
    ApplicationGenerationCoordinator,
)


class ApplicationGenerationReadService:
    """
    Project-scoped read service for persisted application/generation data.

    Thin and deterministic: every query is project-scoped at query level
    via the existing repository methods; no ORM-object-to-DTO mapping is
    duplicated; no server filesystem is accessed; no workspace_root or
    artifact content ever reaches the response boundary.
    """

    def __init__(self) -> None:
        self._app_repo = ApplicationRepository()
        self._gen_repo = ApplicationGenerationRepository()

    # =================================================================
    # Application reads
    # =================================================================

    async def list_applications(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
    ) -> List[ApplicationSummaryResponse]:
        """Return all applications for the project, newest first."""
        rows = await self._app_repo.list_by_project(db, project_id)
        return [ApplicationSummaryResponse.model_validate(r) for r in rows]

    async def get_application(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
    ) -> Optional[ApplicationSummaryResponse]:
        """Return a single application, project-scoped. ``None`` on miss."""
        row = await self._app_repo.get_by_id(db, project_id, application_id)
        if row is None:
            return None
        return ApplicationSummaryResponse.model_validate(row)

    # =================================================================
    # Generation reads
    # =================================================================

    async def list_generations(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
    ) -> Optional[List[ApplicationGenerationSummaryResponse]]:
        """List the persisted generation records for the application.

        Returns ``None`` when the application is not found (caller raises
        ``404``; avoids cross-project existence leaks).
        """
        application = await self._app_repo.get_by_id(db, project_id, application_id)
        if application is None:
            return None
        rows = await self._gen_repo.list_by_application(
            db, project_id, application.source_plan_id
        )
        return [ApplicationGenerationSummaryResponse.model_validate(r) for r in rows]

    async def get_generation(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
        generation_id: uuid.UUID,
    ) -> Optional[ApplicationGenerationDetailResponse]:
        """Return a single persisted generation with its child metadata.

        Verifies both:
        1. application belongs to project
        2. generation belongs to application (same source plan, same project)

        Returns ``None`` on any miss to prevent cross-project existence leaks.
        """
        application = await self._app_repo.get_by_id(db, project_id, application_id)
        if application is None:
            return None

        generation = await self._gen_repo.get_by_id_for_application(
            db, project_id, application.source_plan_id, generation_id
        )
        if generation is None:
            return None

        modules = await self._app_repo.list_modules_by_application(db, application_id)
        artifacts = await self._app_repo.list_artifacts_by_generation(
            db, project_id, generation_id
        )

        return ApplicationGenerationDetailResponse(
            application=ApplicationSummaryResponse.model_validate(application),
            generation=ApplicationGenerationResponse.model_validate(generation),
            specification_summary=_specification_summary(generation.specification),
            modules=[ApplicationModuleResponse.model_validate(m) for m in modules],
            artifacts=[ApplicationArtifactResponse.model_validate(a) for a in artifacts],
        )


def _specification_summary(
    specification: Optional[Dict[str, Any]],
) -> Optional[GenerationSpecificationSummaryResponse]:
    """Derive a public specification summary from the persisted generation
    specification JSON.

    The summary is a deterministic, non-recomputational projection of already
    persisted data.  On structural corruption of the persisted JSON the
    summary is returned as ``None`` rather than exposing internal validation
    errors — the detail endpoint still succeeds, only without the summary.
    """
    if not specification:
        return None
    try:
        parsed = GenerationSpecification.model_validate(specification)
    except (GenerationSpecificationError, PydanticValidationError):
        return None
    return ApplicationGenerationCoordinator._specification_summary(parsed)


application_generation_read_service = ApplicationGenerationReadService()
