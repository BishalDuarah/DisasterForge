import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.organization import Organization, OrganizationMembership
from app.models.user import User
from app.schemas.organization import OrganizationUpdate

class OrganizationRepository:
    async def get_by_id(self, db: AsyncSession, org_id: uuid.UUID) -> Organization | None:
        """
        Retrieves an organization by its UUID.
        """
        result = await db.execute(select(Organization).filter(Organization.id == org_id))
        return result.scalars().first()

    async def list_for_user(self, db: AsyncSession, user_id: uuid.UUID) -> list[Organization]:
        """
        Lists all organizations in which a user has a membership.
        """
        stmt = (
            select(Organization)
            .join(OrganizationMembership, OrganizationMembership.organization_id == Organization.id)
            .filter(OrganizationMembership.user_id == user_id)
        )
        result = await db.execute(stmt)
        return list(result.scalars().all())

    async def create(self, db: AsyncSession, name: str, description: str | None) -> Organization:
        """
        Creates a new organization record.
        """
        db_obj = Organization(
            name=name.strip(),
            description=description.strip() if description else None
        )
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def update(
        self,
        db: AsyncSession,
        db_obj: Organization,
        obj_in: OrganizationUpdate
    ) -> Organization:
        """
        Updates an organization's name or description.
        """
        if obj_in.name is not None:
            db_obj.name = obj_in.name.strip()
        if obj_in.description is not None:
            db_obj.description = obj_in.description.strip() if obj_in.description else None
        db.add(db_obj)
        await db.flush()
        return db_obj

    # --- Membership methods ---

    async def add_member(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        user_id: uuid.UUID,
        role: str
    ) -> OrganizationMembership:
        """
        Creates an organization membership record for a user.
        """
        db_obj = OrganizationMembership(
            organization_id=org_id,
            user_id=user_id,
            role=role
        )
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def get_member(
        self,
        db: AsyncSession,
        org_id: uuid.UUID,
        user_id: uuid.UUID
    ) -> OrganizationMembership | None:
        """
        Gets the membership record for a user in a specific organization.
        """
        stmt = (
            select(OrganizationMembership)
            .filter(
                OrganizationMembership.organization_id == org_id,
                OrganizationMembership.user_id == user_id
            )
        )
        result = await db.execute(stmt)
        return result.scalars().first()

    async def list_members(
        self,
        db: AsyncSession,
        org_id: uuid.UUID
    ) -> list[tuple[OrganizationMembership, User]]:
        """
        Lists all members (memberships joined with users) in an organization.
        """
        stmt = (
            select(OrganizationMembership, User)
            .join(User, OrganizationMembership.user_id == User.id)
            .filter(OrganizationMembership.organization_id == org_id)
        )
        result = await db.execute(stmt)
        return list(result.all())

    async def update_member_role(
        self,
        db: AsyncSession,
        membership: OrganizationMembership,
        role: str
    ) -> OrganizationMembership:
        """
        Updates a member's role within the organization.
        """
        membership.role = role
        db.add(membership)
        await db.flush()
        return membership

    async def remove_member(self, db: AsyncSession, membership: OrganizationMembership) -> None:
        """
        Removes a member from the organization.
        """
        await db.delete(membership)
        await db.flush()

    async def get_owner_count(self, db: AsyncSession, org_id: uuid.UUID) -> int:
        """
        Gets the count of owners in an organization to prevent deleting the last owner.
        """
        from sqlalchemy import func
        stmt = (
            select(func.count(OrganizationMembership.id))
            .filter(
                OrganizationMembership.organization_id == org_id,
                OrganizationMembership.role == "OWNER"
            )
        )
        result = await db.execute(stmt)
        return result.scalar_one()

org_repository = OrganizationRepository()
