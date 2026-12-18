import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.project import Project
from app.repositories.project import project_repository
from app.repositories.organization import org_repository

class ProjectService:
    async def create_project(
        self,
        db: AsyncSession,
        name: str,
        description: str | None,
        disaster_type: str,
        org_id: uuid.UUID,
        creator_id: uuid.UUID
    ) -> Project:
        """
        Creates a project and automatically registers the creator
        as its OWNER within a single transaction. Validates that the creator
        is a member of the parent organization.
        """
        # Validate parent organization membership
        org_membership = await org_repository.get_member(db, org_id, creator_id)
        if not org_membership:
            raise ValueError("Creator must be a member of the parent organization to spawn projects.")

        # Create project metadata
        project = await project_repository.create(
            db,
            name=name,
            description=description,
            disaster_type=disaster_type,
            org_id=org_id,
            created_by=creator_id
        )

        # Set creator as Project OWNER
        await project_repository.add_member(db, project.id, creator_id, role="OWNER")

        # Commit transaction
        await db.commit()
        await db.refresh(project)
        return project

project_service = ProjectService()
