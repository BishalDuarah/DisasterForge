import uuid
from typing import Dict, Any, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories.application import ApplicationRepository
from app.repositories.project import ProjectRepository
from app.repositories.template import (
    ApplicationTemplateRepository,
    TechnologyProfileRepository,
)
from app.models.application import Application, ApplicationModule, ApplicationArtifact
from app.models.project import Project
from app.models.plan import ProjectPlan, ProjectTask


class ApplicationNotFoundError(ValueError):
    """Raised when a project-scoped application does not exist."""
    pass


class ProjectNotFoundError(ValueError):
    """Raised when the owning project does not exist."""
    pass


class SourcePlanNotFoundError(ValueError):
    """Raised when the source ProjectPlan is not found in the project."""
    pass


class SourcePlanNotApprovedError(ValueError):
    """Raised when the source ProjectPlan is not in an APPROVED state."""
    pass


class ModuleNotInApplicationError(ValueError):
    """Raised when a module does not belong to the target application."""
    pass


class TaskNotInProjectError(ValueError):
    """Raised when a project task does not belong to the project."""
    pass


class TemplateNotFoundError(ValueError):
    """Raised when the selected ApplicationTemplate does not exist."""
    pass


class TechnologyProfileNotFoundError(ValueError):
    """Raised when the selected TechnologyProfile does not exist."""
    pass


class ApplicationTemplateUnavailableError(ValueError):
    """Raised when the selected template is not ACTIVE."""
    pass


class TechnologyProfileUnavailableError(ValueError):
    """Raised when the selected technology profile is not ACTIVE."""
    pass


class TemplateProfileMismatchError(ValueError):
    """Raised when the profile is not supported by the selected template."""
    pass


class ApplicationService:
    """
    Domain-safe creation entry points for the application generation domain.

    The service verifies:
      1. the owning project exists,
      2. the source ProjectPlan belongs to that project,
      3. the source ProjectPlan satisfies the lifecycle requirement (APPROVED).

    No AI, no template, no filesystem, and no code generation logic exists
    in this phase. Only a safe persistence foundation is established.
    """

    def __init__(self) -> None:
        self.app_repo = ApplicationRepository()
        self.project_repo = ProjectRepository()
        self.template_repo = ApplicationTemplateRepository()
        self.profile_repo = TechnologyProfileRepository()

    # =================================================================
    # Application
    # =================================================================

    async def create_application(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        source_plan_id: uuid.UUID,
        name: str,
        description: Optional[str] = None,
        created_by: Optional[uuid.UUID] = None,
    ) -> Application:
        await self._require_project(db, project_id)

        plan = await db.get(ProjectPlan, source_plan_id)
        if plan is None:
            raise SourcePlanNotFoundError(
                "Source project plan not found."
            )
        if plan.project_id != project_id:
            raise SourcePlanNotFoundError(
                "Source project plan does not belong to this project."
            )
        if plan.status != "APPROVED":
            raise SourcePlanNotApprovedError(
                "Application generation requires an approved project plan."
            )

        application = await self.app_repo.create(
            db=db,
            project_id=project_id,
            source_plan_id=source_plan_id,
            name=name,
            description=description,
            created_by=created_by,
        )
        await db.commit()
        await db.refresh(application)
        return application

    # =================================================================
    # Template / Technology Profile association (provenance)
    # =================================================================

    async def associate_application_definition(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
        template_id: uuid.UUID,
        technology_profile_id: uuid.UUID,
    ) -> Application:
        """Associate an application with a selected template + technology
        profile, recording reproducible provenance.

        Rejects:
          - an application that is not owned by the project,
          - a nonexistent template or technology profile,
          - a template/profile that is inactive (not available),
          - a profile that is not supported by the selected template.
        """
        application = await self._require_application(
            db, project_id, application_id
        )

        template = await self.template_repo.get_by_id(db, template_id)
        if template is None:
            raise TemplateNotFoundError("Application template not found.")

        profile = await self.profile_repo.get_by_id(db, technology_profile_id)
        if profile is None:
            raise TechnologyProfileNotFoundError(
                "Technology profile not found."
            )

        if template.status != "ACTIVE":
            raise ApplicationTemplateUnavailableError(
                "Application template is not available."
            )
        if profile.status != "ACTIVE":
            raise TechnologyProfileUnavailableError(
                "Technology profile is not available."
            )

        supported = await self.template_repo.profile_is_associated(
            db, template.id, profile.id
        )
        if not supported:
            raise TemplateProfileMismatchError(
                "The technology profile is not supported by the selected "
                "application template."
            )

        application.template_id = template.id
        application.technology_profile_id = profile.id
        await db.commit()
        await db.refresh(application)
        return application

    # =================================================================
    # Module
    # =================================================================

    async def create_module(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
        module_code: str,
        name: str,
        description: Optional[str] = None,
        module_type: Optional[str] = None,
        source_task_id: Optional[uuid.UUID] = None,
    ) -> ApplicationModule:
        await self._require_application(db, project_id, application_id)

        if source_task_id is not None:
            await self._require_task_in_project(db, project_id, source_task_id)

        module = await self.app_repo.create_module(
            db=db,
            application_id=application_id,
            module_code=module_code,
            name=name,
            description=description,
            module_type=module_type,
            source_task_id=source_task_id,
        )
        await db.commit()
        await db.refresh(module)
        return module

    # =================================================================
    # Artifact
    # =================================================================

    async def create_artifact(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
        artifact_path: str,
        module_id: Optional[uuid.UUID] = None,
        source_task_id: Optional[uuid.UUID] = None,
        artifact_type: Optional[str] = None,
        content_metadata: Optional[Dict[str, Any]] = None,
    ) -> ApplicationArtifact:
        await self._require_application(db, project_id, application_id)

        if module_id is not None:
            module = await self.app_repo.get_module_by_id(
                db, application_id, module_id
            )
            if module is None:
                raise ModuleNotInApplicationError(
                    "Module does not belong to this application."
                )

        if source_task_id is not None:
            await self._require_task_in_project(db, project_id, source_task_id)

        artifact = await self.app_repo.create_artifact(
            db=db,
            application_id=application_id,
            artifact_path=artifact_path,
            module_id=module_id,
            source_task_id=source_task_id,
            artifact_type=artifact_type,
            content_metadata=content_metadata,
        )
        await db.commit()
        await db.refresh(artifact)
        return artifact

    # =================================================================
    # Helpers
    # =================================================================

    async def _require_project(
        self, db: AsyncSession, project_id: uuid.UUID
    ) -> Project:
        project = await self.project_repo.get_by_id(db, project_id)
        if project is None:
            raise ProjectNotFoundError("Project not found.")
        return project

    async def _require_application(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
    ) -> Application:
        application = await self.app_repo.get_by_id(
            db, project_id, application_id
        )
        if application is None:
            raise ApplicationNotFoundError(
                "Application not found in this project."
            )
        return application

    async def _require_task_in_project(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        task_id: uuid.UUID,
    ) -> ProjectTask:
        task = await db.get(ProjectTask, task_id)
        if task is None:
            raise TaskNotInProjectError("Project task not found.")
        plan = await db.get(ProjectPlan, task.plan_id)
        if plan is None or plan.project_id != project_id:
            raise TaskNotInProjectError(
                "Task does not belong to this project."
            )
        return task


# =====================================================================
# Module-level singleton
# =====================================================================

application_service = ApplicationService()