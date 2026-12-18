import uuid
from typing import Any, Dict, List, Optional
from sqlalchemy import select, and_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.template import (
    ApplicationTemplate,
    TechnologyProfile,
    application_template_profiles,
)


class ApplicationTemplateRepository:
    """
    Data-access layer for ApplicationTemplate definitions.

    Conventions:
      - All async, using SQLAlchemy 2.x select() style.
      - Templates are GLOBAL reusable platform definitions: no project_id
        scoping exists on lookups.
      - No business logic: code/version duplicate checks and status gating
        belong to the service layer.
      - Transaction ownership belongs to the caller (service layer).
    """

    # =================================================================
    # ApplicationTemplate queries
    # =================================================================

    async def get_by_id(
        self,
        db: AsyncSession,
        template_id: uuid.UUID,
    ) -> ApplicationTemplate | None:
        """Return a template by its UUID."""
        stmt = select(ApplicationTemplate).filter(
            ApplicationTemplate.id == template_id
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def get_by_code_version(
        self,
        db: AsyncSession,
        code: str,
        version: str,
    ) -> ApplicationTemplate | None:
        """Return a template by its stable code + version pair."""
        stmt = select(ApplicationTemplate).filter(
            and_(
                ApplicationTemplate.code == code,
                ApplicationTemplate.version == version,
            )
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_active(
        self,
        db: AsyncSession,
    ) -> List[ApplicationTemplate]:
        """List all available (ACTIVE) templates, ordered by code then version."""
        stmt = (
            select(ApplicationTemplate)
            .filter(ApplicationTemplate.status == "ACTIVE")
            .order_by(ApplicationTemplate.code, ApplicationTemplate.version)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def create(
        self,
        db: AsyncSession,
        code: str,
        name: str,
        version: str,
        description: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
        status: str = "ACTIVE",
    ) -> ApplicationTemplate:
        db_obj = ApplicationTemplate(
            code=code,
            name=name.strip(),
            description=description.strip() if description else None,
            version=version,
            configuration=configuration,
            status=status,
        )
        db.add(db_obj)
        await db.flush()
        return db_obj

    # =================================================================
    # Template <-> Profile association
    # =================================================================

    async def associate_profile(
        self,
        db: AsyncSession,
        template: ApplicationTemplate,
        profile: TechnologyProfile,
    ) -> None:
        """Link a technology profile to a template (many-to-many).

        The association row is written directly on the normalized association
        table. Idempotent (re-linking the same pair is a no-op).
        """
        stmt = (
            pg_insert(application_template_profiles)
            .values(template_id=template.id, profile_id=profile.id)
            .on_conflict_do_nothing()
        )
        await db.execute(stmt)
        await db.flush()

    async def profile_is_associated(
        self,
        db: AsyncSession,
        template_id: uuid.UUID,
        profile_id: uuid.UUID,
    ) -> bool:
        """Return True if the profile is associated with the template."""
        stmt = (
            select(application_template_profiles.c.template_id)
            .where(
                and_(
                    application_template_profiles.c.template_id == template_id,
                    application_template_profiles.c.profile_id == profile_id,
                )
            )
        )
        res = await db.execute(stmt)
        return res.scalar() is not None

    async def list_profiles_for_template(
        self,
        db: AsyncSession,
        template_id: uuid.UUID,
    ) -> List[TechnologyProfile]:
        """List technology profiles associated with a template."""
        stmt = (
            select(TechnologyProfile)
            .join(
                application_template_profiles,
                application_template_profiles.c.profile_id == TechnologyProfile.id,
            )
            .filter(application_template_profiles.c.template_id == template_id)
            .order_by(TechnologyProfile.code, TechnologyProfile.version)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())


class TechnologyProfileRepository:
    """
    Data-access layer for TechnologyProfile definitions.

    Profiles are GLOBAL reusable platform definitions: no project_id scoping
    exists on lookups. No business logic; transaction ownership belongs to the
    caller (service layer).
    """

    # =================================================================
    # TechnologyProfile queries
    # =================================================================

    async def get_by_id(
        self,
        db: AsyncSession,
        profile_id: uuid.UUID,
    ) -> TechnologyProfile | None:
        """Return a technology profile by its UUID."""
        stmt = select(TechnologyProfile).filter(
            TechnologyProfile.id == profile_id
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def get_by_code_version(
        self,
        db: AsyncSession,
        code: str,
        version: str,
    ) -> TechnologyProfile | None:
        """Return a profile by its stable code + version pair."""
        stmt = select(TechnologyProfile).filter(
            and_(
                TechnologyProfile.code == code,
                TechnologyProfile.version == version,
            )
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_active(
        self,
        db: AsyncSession,
    ) -> List[TechnologyProfile]:
        """List all available (ACTIVE) profiles, ordered by code then version."""
        stmt = (
            select(TechnologyProfile)
            .filter(TechnologyProfile.status == "ACTIVE")
            .order_by(TechnologyProfile.code, TechnologyProfile.version)
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def create(
        self,
        db: AsyncSession,
        code: str,
        name: str,
        version: str,
        description: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
        status: str = "ACTIVE",
    ) -> TechnologyProfile:
        db_obj = TechnologyProfile(
            code=code,
            name=name.strip(),
            description=description.strip() if description else None,
            version=version,
            configuration=configuration,
            status=status,
        )
        db.add(db_obj)
        await db.flush()
        return db_obj


application_template_repository = ApplicationTemplateRepository()
technology_profile_repository = TechnologyProfileRepository()