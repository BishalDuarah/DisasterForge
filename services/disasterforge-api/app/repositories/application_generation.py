"""
Sprint 5.3D — Application Generation repository.

Data-access layer for ``ApplicationGeneration`` audit/lifecycle records.

Conventions:
  - All async, using SQLAlchemy 2.x select() style.
  - lookup methods are project-scoped: ``get_by_id``, ``list_by_project``,
    ``get_latest_by_project`` and ``get_by_status`` all take ``project_id``.
  - No business logic: status transitions, lifecycle rules, and provenance
    validation belong to the service layer.
  - Transaction ownership belongs to the caller (service layer).
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.application_generation import ApplicationGeneration


class ApplicationGenerationRepository:
    """
    Data-access layer for ApplicationGeneration records.
    """

    # =================================================================
    # Lookups (project-scoped)
    # =================================================================

    async def get_by_id(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
    ) -> ApplicationGeneration | None:
        """Return a generation record only if it belongs to the project."""
        stmt = select(ApplicationGeneration).filter(
            and_(
                ApplicationGeneration.id == generation_id,
                ApplicationGeneration.project_id == project_id,
            )
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_by_project(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        status_filter: Optional[str] = None,
    ) -> List[ApplicationGeneration]:
        """List all generation records for a project, newest first.

        Ordering is deterministic: newest ``created_at`` first, ties broken by
        ``id`` descending.
        """
        stmt = select(ApplicationGeneration).filter(
            ApplicationGeneration.project_id == project_id
        )
        if status_filter is not None:
            stmt = stmt.filter(ApplicationGeneration.status == status_filter)
        stmt = stmt.order_by(
            ApplicationGeneration.created_at.desc(),
            ApplicationGeneration.id.desc(),
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def get_latest_by_project(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
    ) -> ApplicationGeneration | None:
        """Return the latest generation record for a project.

        Deterministic: newest ``created_at`` first, ties broken by ``id``
        descending.
        """
        stmt = (
            select(ApplicationGeneration)
            .filter(ApplicationGeneration.project_id == project_id)
            .order_by(
                ApplicationGeneration.created_at.desc(),
                ApplicationGeneration.id.desc(),
            )
            .limit(1)
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def get_by_status(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        status: str,
    ) -> List[ApplicationGeneration]:
        """List generation records for a project in a given status."""
        return await self.list_by_project(db, project_id, status_filter=status)

    async def list_by_application(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        source_plan_id: uuid.UUID,
    ) -> List[ApplicationGeneration]:
        """List the generation records for an application, project-scoped.

        Generations and applications carry no direct reference to each other;
        an application is linked to its generations through the shared approved
        source plan (``Application.source_plan_id`` == ``ApplicationGeneration.
        source_plan_id``), the same authoritative linkage the generation
        pipeline uses. Ordering is deterministic and matches ``list_by_project``:
        newest ``created_at`` first, ties broken by ``id`` descending.
        """
        stmt = select(ApplicationGeneration).filter(
            and_(
                ApplicationGeneration.project_id == project_id,
                ApplicationGeneration.source_plan_id == source_plan_id,
            )
        )
        stmt = stmt.order_by(
            ApplicationGeneration.created_at.desc(),
            ApplicationGeneration.id.desc(),
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def get_by_id_for_application(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        source_plan_id: uuid.UUID,
        generation_id: uuid.UUID,
    ) -> ApplicationGeneration | None:
        """Return a generation only if it belongs to the project AND to the
        application derived from ``source_plan_id``.

        The URL carries ``project_id``, ``application_id``, and
        ``generation_id``; the application/generation linkage is enforced at
        the query level so a generation of another application (or another
        project) never resolves to a row.
        """
        stmt = select(ApplicationGeneration).filter(
            and_(
                ApplicationGeneration.id == generation_id,
                ApplicationGeneration.project_id == project_id,
                ApplicationGeneration.source_plan_id == source_plan_id,
            )
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    # =================================================================
    # Create
    # =================================================================

    async def create(
        self,
        db: AsyncSession,
        *,
        id: Optional[uuid.UUID] = None,
        project_id: uuid.UUID,
        source_plan_id: uuid.UUID,
        source_plan_version: int,
        template_id: uuid.UUID,
        technology_profile_id: uuid.UUID,
        agent_type: str,
        agent_version: str,
        prompt_version: str,
        provider: str,
        model: str,
        user_request: str,
        input_snapshot: Dict[str, Any],
        created_by: Optional[uuid.UUID] = None,
    ) -> ApplicationGeneration:
        """Flush a new RUNNING generation record. Caller owns the commit.

        ``id`` is optional: when supplied (server-pre-allocated, Sprint 6.5
        workspace recoverability) the persisted identifier equals the
        workspace directory suffix; otherwise the model default is used.
        """
        db_obj = ApplicationGeneration(
            id=id,
            project_id=project_id,
            source_plan_id=source_plan_id,
            source_plan_version=source_plan_version,
            template_id=template_id,
            technology_profile_id=technology_profile_id,
            status="RUNNING",
            agent_type=agent_type,
            agent_version=agent_version,
            prompt_version=prompt_version,
            provider=provider,
            model=model,
            user_request=user_request,
            input_snapshot=input_snapshot,
            created_by=created_by,
        )
        db.add(db_obj)
        await db.flush()
        return db_obj

    # =================================================================
    # Update
    # =================================================================

    async def update(
        self,
        db: AsyncSession,
        db_obj: ApplicationGeneration,
        *,
        status: str,
        specification: Optional[Dict[str, Any]] = None,
        completed_at: Optional[datetime] = None,
        latency_ms: Optional[int] = None,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        total_tokens: Optional[int] = None,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        agent_version: Optional[str] = None,
        prompt_version: Optional[str] = None,
    ) -> ApplicationGeneration:
        """Apply a lifecycle update to an existing record.

        Immutable fields (source plan, template, technology profile,
        input snapshot) cannot be changed through this method at all.
        Caller owns the commit.
        """
        db_obj.status = status
        if completed_at is not None:
            db_obj.completed_at = completed_at
        if specification is not None:
            db_obj.specification = specification
        if latency_ms is not None:
            db_obj.latency_ms = latency_ms
        if input_tokens is not None:
            db_obj.input_tokens = input_tokens
        if output_tokens is not None:
            db_obj.output_tokens = output_tokens
        if total_tokens is not None:
            db_obj.total_tokens = total_tokens
        if error_code is not None:
            db_obj.error_code = error_code
        if error_message is not None:
            db_obj.error_message = error_message
        if provider is not None:
            db_obj.provider = provider
        if model is not None:
            db_obj.model = model
        if agent_version is not None:
            db_obj.agent_version = agent_version
        if prompt_version is not None:
            db_obj.prompt_version = prompt_version
        db.add(db_obj)
        await db.flush()
        return db_obj


application_generation_repository = ApplicationGenerationRepository()