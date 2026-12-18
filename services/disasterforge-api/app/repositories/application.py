import uuid
from typing import Dict, Any, List, Optional
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.models.application import Application, ApplicationModule, ApplicationArtifact


class ApplicationRepository:
    """
    Data-access layer for the application generation domain.

    Conventions:
      - All async, using SQLAlchemy 2.x select() style.
      - project/application ownership boundaries preserved on every lookup.
      - No business logic: validation of cross-project references and source
        plan lifecycle belongs to the service layer.
      - Transaction ownership belongs to the caller (service layer).
    """

    # =================================================================
    # Application queries
    # =================================================================

    async def get_by_id(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
    ) -> Application | None:
        """Return an application only if it belongs to the given project."""
        stmt = (
            select(Application)
            .filter(
                and_(
                    Application.id == application_id,
                    Application.project_id == project_id,
                )
            )
            .options(selectinload(Application.modules))
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_by_project(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
    ) -> List[Application]:
        """List all applications for a project, newest first.

        Ordering is deterministic: newest ``created_at`` first, ties broken by
        ``id`` descending.
        """
        stmt = (
            select(Application)
            .filter(Application.project_id == project_id)
            .order_by(Application.created_at.desc(), Application.id.desc())
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def get_by_source_plan(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        source_plan_id: uuid.UUID,
    ) -> Application | None:
        """Return the application generated from a plan, project-scoped."""
        stmt = (
            select(Application)
            .filter(
                and_(
                    Application.project_id == project_id,
                    Application.source_plan_id == source_plan_id,
                )
            )
            .options(selectinload(Application.modules))
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def create(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        source_plan_id: uuid.UUID,
        name: str,
        description: Optional[str] = None,
        created_by: Optional[uuid.UUID] = None,
    ) -> Application:
        db_obj = Application(
            project_id=project_id,
            source_plan_id=source_plan_id,
            name=name.strip(),
            description=description.strip() if description else None,
            status="DRAFT",
            created_by=created_by,
        )
        db.add(db_obj)
        await db.flush()
        return db_obj

    # =================================================================
    # ApplicationModule queries
    # =================================================================

    async def get_module_by_id(
        self,
        db: AsyncSession,
        application_id: uuid.UUID,
        module_id: uuid.UUID,
    ) -> ApplicationModule | None:
        """Return a module only if it belongs to the given application."""
        stmt = (
            select(ApplicationModule)
            .filter(
                and_(
                    ApplicationModule.id == module_id,
                    ApplicationModule.application_id == application_id,
                )
            )
            .options(selectinload(ApplicationModule.source_task))
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_modules_by_application(
        self,
        db: AsyncSession,
        application_id: uuid.UUID,
    ) -> List[ApplicationModule]:
        """List all modules for an application ordered by module_code."""
        stmt = (
            select(ApplicationModule)
            .filter(ApplicationModule.application_id == application_id)
            .order_by(ApplicationModule.module_code)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def create_module(
        self,
        db: AsyncSession,
        application_id: uuid.UUID,
        module_code: str,
        name: str,
        description: Optional[str] = None,
        module_type: Optional[str] = None,
        source_task_id: Optional[uuid.UUID] = None,
    ) -> ApplicationModule:
        db_obj = ApplicationModule(
            application_id=application_id,
            module_code=module_code.strip(),
            name=name.strip(),
            description=description.strip() if description else None,
            module_type=module_type.strip() if module_type else None,
            source_task_id=source_task_id,
        )
        db.add(db_obj)
        await db.flush()
        return db_obj

    # =================================================================
    # ApplicationArtifact queries
    # =================================================================

    async def get_artifact_by_id(
        self,
        db: AsyncSession,
        application_id: uuid.UUID,
        artifact_id: uuid.UUID,
    ) -> ApplicationArtifact | None:
        """Return an artifact only if it belongs to the given application."""
        stmt = (
            select(ApplicationArtifact)
            .filter(
                and_(
                    ApplicationArtifact.id == artifact_id,
                    ApplicationArtifact.application_id == application_id,
                )
            )
            .options(selectinload(ApplicationArtifact.module))
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_artifacts_by_application(
        self,
        db: AsyncSession,
        application_id: uuid.UUID,
    ) -> List[ApplicationArtifact]:
        """List all artifacts for an application ordered by artifact_path."""
        stmt = (
            select(ApplicationArtifact)
            .filter(ApplicationArtifact.application_id == application_id)
            .order_by(ApplicationArtifact.artifact_path)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def list_artifacts_by_module(
        self,
        db: AsyncSession,
        application_id: uuid.UUID,
        module_id: uuid.UUID,
    ) -> List[ApplicationArtifact]:
        """List artifacts of a module, scoped to the owning application."""
        stmt = (
            select(ApplicationArtifact)
            .filter(
                and_(
                    ApplicationArtifact.application_id == application_id,
                    ApplicationArtifact.module_id == module_id,
                )
            )
            .order_by(ApplicationArtifact.artifact_path)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def list_artifacts_by_generation(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
    ) -> List[ApplicationArtifact]:
        """List artifacts persisted by a generation, scoped to the project.

        The listing joins through the owning ``Application`` so a generation
        of another project can never leak artifacts into this project's view.
        """
        stmt = (
            select(ApplicationArtifact)
            .join(Application, Application.id == ApplicationArtifact.application_id)
            .filter(
                and_(
                    Application.project_id == project_id,
                    ApplicationArtifact.generation_id == generation_id,
                )
            )
            .order_by(ApplicationArtifact.artifact_path)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def get_artifact_by_id_for_generation(
        self,
        db: AsyncSession,
        *,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
        generation_id: uuid.UUID,
        artifact_id: uuid.UUID,
    ) -> ApplicationArtifact | None:
        """Return an artifact only if it belongs to the project AND the given
        application AND generation.

        The lookup joins through the owning ``Application`` so an artifact of
        another project, another application, or another generation never
        resolves to a row (no cross-project existence leaks).
        """
        stmt = (
            select(ApplicationArtifact)
            .join(Application, Application.id == ApplicationArtifact.application_id)
            .filter(
                and_(
                    Application.project_id == project_id,
                    ApplicationArtifact.application_id == application_id,
                    ApplicationArtifact.generation_id == generation_id,
                    ApplicationArtifact.id == artifact_id,
                )
            )
            .options(selectinload(ApplicationArtifact.module))
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def create_artifact(
        self,
        db: AsyncSession,
        application_id: uuid.UUID,
        artifact_path: str,
        module_id: Optional[uuid.UUID] = None,
        source_task_id: Optional[uuid.UUID] = None,
        artifact_type: Optional[str] = None,
        content_metadata: Optional[Dict[str, Any]] = None,
        status: str = "PENDING",
        generation_id: Optional[uuid.UUID] = None,
        size: Optional[int] = None,
        sha256: Optional[str] = None,
    ) -> ApplicationArtifact:
        db_obj = ApplicationArtifact(
            application_id=application_id,
            generation_id=generation_id,
            module_id=module_id,
            source_task_id=source_task_id,
            artifact_path=artifact_path.strip(),
            artifact_type=artifact_type.strip() if artifact_type else None,
            content_metadata=content_metadata,
            size=size,
            sha256=sha256.strip() if sha256 else None,
            status=status,
        )
        db.add(db_obj)
        await db.flush()
        return db_obj

    # =================================================================
    # Traceability queries (project scoped)
    # =================================================================

    async def list_modules_for_task(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        task_id: uuid.UUID,
    ) -> List[ApplicationModule]:
        """Return modules traced back to a task, scoped to the project."""
        stmt = (
            select(ApplicationModule)
            .join(Application, Application.id == ApplicationModule.application_id)
            .filter(
                and_(
                    Application.project_id == project_id,
                    ApplicationModule.source_task_id == task_id,
                )
            )
            .order_by(ApplicationModule.module_code)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def list_artifacts_for_task(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        task_id: uuid.UUID,
    ) -> List[ApplicationArtifact]:
        """Return artifacts traced back to a task, scoped to the project."""
        stmt = (
            select(ApplicationArtifact)
            .join(Application, Application.id == ApplicationArtifact.application_id)
            .filter(
                and_(
                    Application.project_id == project_id,
                    ApplicationArtifact.source_task_id == task_id,
                )
            )
            .order_by(ApplicationArtifact.artifact_path)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())


application_repository = ApplicationRepository()