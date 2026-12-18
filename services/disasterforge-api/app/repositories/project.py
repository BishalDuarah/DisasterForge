import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.project import Project, ProjectMembership
from app.models.user import User
from app.schemas.project import ProjectUpdate

class ProjectRepository:
    async def get_by_id(self, db: AsyncSession, project_id: uuid.UUID) -> Project | None:
        """
        Retrieves a project by its UUID.
        """
        result = await db.execute(select(Project).filter(Project.id == project_id))
        return result.scalars().first()

    async def list_for_user(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        org_id: uuid.UUID | None = None
    ) -> list[Project]:
        """
        Lists all projects that the user has access to (via project memberships).
        Optionally filters by parent organization ID.
        """
        stmt = (
            select(Project)
            .join(ProjectMembership, ProjectMembership.project_id == Project.id)
            .filter(ProjectMembership.user_id == user_id)
        )
        if org_id is not None:
            stmt = stmt.filter(Project.organization_id == org_id)
        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def create(
        self,
        db: AsyncSession,
        name: str,
        description: str | None,
        disaster_type: str,
        org_id: uuid.UUID,
        created_by: uuid.UUID
    ) -> Project:
        """
        Creates a new project database record.
        """
        db_obj = Project(
            organization_id=org_id,
            name=name.strip(),
            description=description.strip() if description else None,
            disaster_type=disaster_type.lower().strip(),
            status="ACTIVE",
            created_by=created_by
        )
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def update(
        self,
        db: AsyncSession,
        db_obj: Project,
        obj_in: ProjectUpdate
    ) -> Project:
        """
        Updates a project's details (name, description, status, disaster_type).
        """
        if obj_in.name is not None:
            db_obj.name = obj_in.name.strip()
        if obj_in.description is not None:
            db_obj.description = obj_in.description.strip() if obj_in.description else None
        if obj_in.disaster_type is not None:
            db_obj.disaster_type = obj_in.disaster_type.lower().strip()
        if obj_in.status is not None:
            db_obj.status = obj_in.status
        db.add(db_obj)
        await db.flush()
        return db_obj

    # --- Project Membership methods ---

    async def add_member(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str
    ) -> ProjectMembership:
        """
        Adds a user to a project with a specific role.
        """
        db_obj = ProjectMembership(
            project_id=project_id,
            user_id=user_id,
            role=role
        )
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def get_member(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        user_id: uuid.UUID
    ) -> ProjectMembership | None:
        """
        Gets the project membership record for a user.
        """
        stmt = (
            select(ProjectMembership)
            .filter(
                ProjectMembership.project_id == project_id,
                ProjectMembership.user_id == user_id
            )
        )
        result = await db.execute(stmt)
        return result.scalars().first()

    async def list_members(
        self,
        db: AsyncSession,
        project_id: uuid.UUID
    ) -> list[tuple[ProjectMembership, User]]:
        """
        Lists all project members (memberships joined with users) for a project.
        """
        stmt = (
            select(ProjectMembership, User)
            .join(User, ProjectMembership.user_id == User.id)
            .filter(ProjectMembership.project_id == project_id)
        )
        result = await db.execute(stmt)
        return list(result.all())

    async def update_member_role(
        self,
        db: AsyncSession,
        membership: ProjectMembership,
        role: str
    ) -> ProjectMembership:
        """
        Modifies a member's role on the project.
        """
        membership.role = role
        db.add(membership)
        await db.flush()
        return membership

    async def remove_member(self, db: AsyncSession, membership: ProjectMembership) -> None:
        """
        Removes a member from the project.
        """
        await db.delete(membership)
        await db.flush()

    async def get_owner_count(self, db: AsyncSession, project_id: uuid.UUID) -> int:
        """
        Counts project owners to prevent leaving a project owner-less.
        """
        from sqlalchemy import func
        stmt = (
            select(func.count(ProjectMembership.id))
            .filter(
                ProjectMembership.project_id == project_id,
                ProjectMembership.role == "OWNER"
            )
        )
        result = await db.execute(stmt)
        return result.scalar_one()

project_repository = ProjectRepository()
