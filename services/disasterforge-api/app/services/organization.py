import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.organization import Organization
from app.repositories.organization import org_repository

class OrganizationService:
    async def create_organization(
        self,
        db: AsyncSession,
        name: str,
        description: str | None,
        creator_id: uuid.UUID
    ) -> Organization:
        """
        Creates an organization and automatically registers the creator
        as its OWNER within a single transaction.
        """
        # Create organization
        org = await org_repository.create(db, name, description)

        # Link creator as OWNER
        await org_repository.add_member(db, org.id, creator_id, role="OWNER")

        # Commit the transaction block
        await db.commit()
        await db.refresh(org)
        return org

org_service = OrganizationService()
