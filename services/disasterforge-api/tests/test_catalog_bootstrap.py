"""
Canonical application catalog bootstrap tests (Sprint 5 Phase 1).

Covers:
  1. Empty database: bootstrap creates the canonical ApplicationTemplate,
     the canonical TechnologyProfile and their association.
  2. Idempotency: a second run creates nothing; exactly one of each remains.
  3. Existing valid (canonical) definitions are reused without duplicates.
  4. Existing conflicting definitions fail clearly and are never
     overwritten, with zero side effects.
  5. Association idempotency: the association is created once and reused.
  6. The association is created through template_profile_service (existing
     validation/service path stays authoritative).
  7. No project-specific records (users, orgs, projects, applications,
     generations) are created by the bootstrap.
"""
import pytest
from sqlalchemy import func, select

from app.db.session import async_session_maker
from app.models.application import Application
from app.models.application_generation import ApplicationGeneration
from app.models.organization import Organization
from app.models.project import Project
from app.models.template import (
    ApplicationTemplate,
    TechnologyProfile,
    application_template_profiles,
)
from app.models.user import User
from app.repositories.template import (
    ApplicationTemplateRepository,
    TechnologyProfileRepository,
)
from app.services.catalog_bootstrap import (
    CANONICAL_TECHNOLOGY_PROFILE,
    CANONICAL_TEMPLATE,
    CatalogBootstrapConflictError,
    bootstrap_canonical_catalog,
)
from app.services.template import template_profile_service


async def _count(session, model):
    stmt = select(func.count()).select_from(model)
    return (await session.execute(stmt)).scalar_one()


async def _association_count(session):
    stmt = select(func.count()).select_from(application_template_profiles)
    return (await session.execute(stmt)).scalar_one()


# ---------------------------------------------------------------------------
# 1. Empty database
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_bootstrap_empty_database_creates_canonical_catalog():
    async with async_session_maker() as session:
        result = await bootstrap_canonical_catalog(session)

        assert result.template_created is True
        assert result.technology_profile_created is True
        assert result.association_created is True

        template = result.template
        assert template.code == CANONICAL_TEMPLATE["code"]
        assert template.name == CANONICAL_TEMPLATE["name"]
        assert template.version == CANONICAL_TEMPLATE["version"]
        assert template.description == CANONICAL_TEMPLATE["description"]
        assert template.configuration == CANONICAL_TEMPLATE["configuration"]
        assert template.status == "ACTIVE"

        profile = result.technology_profile
        assert profile.code == CANONICAL_TECHNOLOGY_PROFILE["code"]
        assert profile.name == CANONICAL_TECHNOLOGY_PROFILE["name"]
        assert profile.version == CANONICAL_TECHNOLOGY_PROFILE["version"]
        assert profile.description == CANONICAL_TECHNOLOGY_PROFILE["description"]
        assert profile.configuration == CANONICAL_TECHNOLOGY_PROFILE["configuration"]
        assert profile.status == "ACTIVE"

        template_repo = ApplicationTemplateRepository()
        linked = await template_repo.profile_is_associated(
            session, template.id, profile.id
        )
        assert linked is True

        assert await _count(session, ApplicationTemplate) == 1
        assert await _count(session, TechnologyProfile) == 1
        assert await _association_count(session) == 1


# ---------------------------------------------------------------------------
# 2. Idempotency
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_bootstrap_second_run_is_idempotent():
    async with async_session_maker() as session:
        first = await bootstrap_canonical_catalog(session)
        first_template_id = first.template.id
        first_profile_id = first.technology_profile.id

    async with async_session_maker() as session:
        second = await bootstrap_canonical_catalog(session)

        assert second.template_created is False
        assert second.technology_profile_created is False
        assert second.association_created is False
        assert second.template.id == first_template_id
        assert second.technology_profile.id == first_profile_id

        assert await _count(session, ApplicationTemplate) == 1
        assert await _count(session, TechnologyProfile) == 1
        assert await _association_count(session) == 1


# ---------------------------------------------------------------------------
# 3. Existing valid definitions are reused
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_bootstrap_reuses_existing_valid_definitions():
    async with async_session_maker() as session:
        existing_template = await template_profile_service.create_template(
            db=session, **CANONICAL_TEMPLATE
        )
        existing_profile = await template_profile_service.create_technology_profile(
            db=session, **CANONICAL_TECHNOLOGY_PROFILE
        )
        await template_profile_service.associate_profile_with_template(
            db=session,
            template_id=existing_template.id,
            profile_id=existing_profile.id,
        )
        existing_template_id = existing_template.id
        existing_profile_id = existing_profile.id

    async with async_session_maker() as session:
        result = await bootstrap_canonical_catalog(session)

        assert result.template_created is False
        assert result.technology_profile_created is False
        assert result.association_created is False
        assert result.template.id == existing_template_id
        assert result.technology_profile.id == existing_profile_id
        assert result.template.name == CANONICAL_TEMPLATE["name"]
        assert result.technology_profile.configuration == (
            CANONICAL_TECHNOLOGY_PROFILE["configuration"]
        )

        assert await _count(session, ApplicationTemplate) == 1
        assert await _count(session, TechnologyProfile) == 1
        assert await _association_count(session) == 1


# ---------------------------------------------------------------------------
# 4. Conflicting definitions fail without overwrite
# ---------------------------------------------------------------------------

@pytest.mark.anyio
@pytest.mark.parametrize(
    ("field", "override"),
    [
        ("name", "Renamed Template"),
        ("description", "A different description."),
        ("configuration", {"structure": {"layers": ["mobile"]}}),
        ("status", "INACTIVE"),
    ],
)
async def test_bootstrap_conflicting_template_fails_without_overwrite(
    field, override
):
    conflicting = {**CANONICAL_TEMPLATE, field: override}
    async with async_session_maker() as session:
        existing = await template_profile_service.create_template(
            db=session, **conflicting
        )
        existing_id = existing.id

    async with async_session_maker() as session:
        with pytest.raises(CatalogBootstrapConflictError) as excinfo:
            await bootstrap_canonical_catalog(session)
        assert field in str(excinfo.value)

        assert await _count(session, ApplicationTemplate) == 1
        assert await _count(session, TechnologyProfile) == 0
        assert await _association_count(session) == 0

        refreshed = await ApplicationTemplateRepository().get_by_code_version(
            session,
            CANONICAL_TEMPLATE["code"],
            CANONICAL_TEMPLATE["version"],
        )
        assert refreshed.id == existing_id
        assert getattr(refreshed, field) == override


@pytest.mark.anyio
async def test_bootstrap_conflicting_profile_fails_without_overwrite():
    conflicting = {
        **CANONICAL_TECHNOLOGY_PROFILE,
        "configuration": {
            "frontend": "Vue/JavaScript",
            "backend": "Flask/Python",
            "database": "SQLite",
            "api": "REST",
        },
    }
    async with async_session_maker() as session:
        existing = await template_profile_service.create_technology_profile(
            db=session, **conflicting
        )
        existing_id = existing.id

    async with async_session_maker() as session:
        with pytest.raises(CatalogBootstrapConflictError) as excinfo:
            await bootstrap_canonical_catalog(session)
        assert "configuration" in str(excinfo.value)

        assert await _count(session, ApplicationTemplate) == 0
        assert await _count(session, TechnologyProfile) == 1
        assert await _association_count(session) == 0

        refreshed = await TechnologyProfileRepository().get_by_code_version(
            session,
            CANONICAL_TECHNOLOGY_PROFILE["code"],
            CANONICAL_TECHNOLOGY_PROFILE["version"],
        )
        assert refreshed.id == existing_id
        assert refreshed.configuration == conflicting["configuration"]


# ---------------------------------------------------------------------------
# 5. Association idempotency
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_bootstrap_association_is_idempotent():
    async with async_session_maker() as session:
        template = await template_profile_service.create_template(
            db=session, **CANONICAL_TEMPLATE
        )
        profile = await template_profile_service.create_technology_profile(
            db=session, **CANONICAL_TECHNOLOGY_PROFILE
        )

    async with async_session_maker() as session:
        first = await bootstrap_canonical_catalog(session)
        assert first.association_created is True

    async with async_session_maker() as session:
        second = await bootstrap_canonical_catalog(session)
        assert second.association_created is False

        template_repo = ApplicationTemplateRepository()
        linked = await template_repo.profile_is_associated(
            session, first.template.id, first.technology_profile.id
        )
        assert linked is True
        assert await _association_count(session) == 1
        assert await _count(session, ApplicationTemplate) == 1
        assert await _count(session, TechnologyProfile) == 1


# ---------------------------------------------------------------------------
# 6. Association uses the existing validation/service path
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_bootstrap_association_uses_existing_service_path(monkeypatch):
    calls = []
    original = template_profile_service.associate_profile_with_template

    async def spy(*args, **kwargs):
        calls.append((kwargs.get("template_id"), kwargs.get("profile_id")))
        return await original(*args, **kwargs)

    monkeypatch.setattr(
        template_profile_service, "associate_profile_with_template", spy
    )

    async with async_session_maker() as session:
        first = await bootstrap_canonical_catalog(session)
        assert calls == [(first.template.id, first.technology_profile.id)]

    async with async_session_maker() as session:
        second = await bootstrap_canonical_catalog(session)
        assert second.association_created is False
        assert len(calls) == 1


# ---------------------------------------------------------------------------
# 7. No project-specific records
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_bootstrap_creates_no_project_specific_records():
    async with async_session_maker() as session:
        result = await bootstrap_canonical_catalog(session)

        assert await _count(session, ApplicationTemplate) == 1
        assert await _count(session, TechnologyProfile) == 1
        assert await _association_count(session) == 1
        assert result.template.code == CANONICAL_TEMPLATE["code"]
        assert result.technology_profile.code == CANONICAL_TECHNOLOGY_PROFILE["code"]

        assert await _count(session, User) == 0
        assert await _count(session, Organization) == 0
        assert await _count(session, Project) == 0
        assert await _count(session, Application) == 0
        assert await _count(session, ApplicationGeneration) == 0
