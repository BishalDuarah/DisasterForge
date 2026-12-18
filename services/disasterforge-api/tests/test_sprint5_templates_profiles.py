"""
Sprint 5.2 — Application Templates & Technology Profiles Test Suite.

Domain foundation only. No AI, no generation, no filesystem, no REST endpoints.

Covers:
  1.  ApplicationTemplate creation (code, version, configuration, status).
  2.  Duplicate template code/version rejected (service + DB constraint).
  3.  Template configuration validity (malformed / non-serializable).
  4.  Template active/inactive availability behavior.
  5.  TechnologyProfile creation (code, version, configuration structure).
  6.  Duplicate profile code/version rejected.
  7.  Profile configuration structure and no-secret behavior.
  8.  Template <-> Profile many-to-many association.
  9.  Application -> template/profile association (provenance).
  10. Nonexistent template/profile rejected.
  11. Unavailable (inactive) definitions rejected.
  12. Unsupported profile/template pairing rejected.
  13. Application retains project ownership after association.
  14. Template/profile reusability across projects (global definitions).
  15. Project isolation of the application association service path.
  16. Provenance: Application identifies template/profile including versions.
"""
import uuid
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from app.db.session import async_session_maker
from app.models.user import User
from app.models.organization import Organization
from app.models.project import Project
from app.models.architecture import Architecture
from app.models.plan import ProjectPlan
from app.models.application import Application
from app.models.template import (
    ApplicationTemplate,
    TechnologyProfile,
    application_template_profiles,
)
from app.repositories.application import ApplicationRepository
from app.repositories.template import (
    ApplicationTemplateRepository,
    TechnologyProfileRepository,
)
from app.services.application import (
    application_service,
    ApplicationNotFoundError,
    TemplateNotFoundError,
    TechnologyProfileNotFoundError,
    ApplicationTemplateUnavailableError,
    TechnologyProfileUnavailableError,
    TemplateProfileMismatchError,
)
from app.services.template import (
    template_profile_service,
    TemplateCodeVersionExistsError,
    TechnologyProfileCodeVersionExistsError,
    TemplateNotFoundError as TemplateServiceNotFoundError,
    TechnologyProfileNotFoundError as ProfileServiceNotFoundError,
    DefinitionUnavailableError,
    InvalidConfigurationError,
    InvalidStatusError,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _user(suffix=""):
    return User(
        id=uuid.uuid4(),
        name=f"User{suffix}",
        email=f"user{suffix}@test.com",
        password_hash="hash",
        is_active=True,
    )


def _org(suffix=""):
    return Organization(id=uuid.uuid4(), name=f"Org{suffix}")


def _project(org_id, suffix=""):
    return Project(
        id=uuid.uuid4(),
        name=f"Project{suffix}",
        description="desc",
        disaster_type="flood",
        organization_id=org_id,
    )


def _arch(project_id, user_id, version=1):
    return Architecture(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title="Arch",
        architecture_style="MODULAR_MONOLITH",
        description="Core arch",
        status="APPROVED",
        source="AI_GENERATED",
        created_by=user_id,
    )


def _plan(project_id, arch_id, arch_version, user_id, version=1, status="APPROVED"):
    return ProjectPlan(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title=f"Plan v{version}",
        description="Plan desc",
        status=status,
        source="AI_GENERATED",
        source_architecture_id=arch_id,
        source_architecture_version=arch_version,
        created_by=user_id,
    )


async def _seed_approved_context(session, suffix=""):
    """Seed user/org/project/arch/plan and return the key objects."""
    user = _user(suffix)
    org = _org(suffix)
    session.add(user)
    session.add(org)
    await session.flush()
    project = _project(org.id, suffix)
    session.add(project)
    await session.flush()
    arch = _arch(project.id, user.id)
    session.add(arch)
    await session.flush()
    plan = _plan(project.id, arch.id, arch.version, user.id)
    session.add(plan)
    await session.flush()
    await session.commit()
    return user, org, project, arch, plan


async def _seed_application(session, suffix=""):
    """Seed the full user/org/project/arch/plan chain plus an application."""
    user, org, project, arch, plan = await _seed_approved_context(session, suffix)
    app = await application_service.create_application(
        db=session,
        project_id=project.id,
        source_plan_id=plan.id,
        name=f"App {suffix}",
    )
    return user, org, project, arch, plan, app


async def _seed_linked_definition(session, template_code="incident-management",
                                  profile_code="react-fastapi-postgresql"):
    """Create a template + technology profile and link them (many-to-many)."""
    template = await template_profile_service.create_template(
        db=session,
        code=template_code,
        name="Incident Management",
        version="1.0",
        description="Generic incident management web application.",
        configuration={"structure": {"layers": ["web", "api", "data"]}},
    )
    profile = await template_profile_service.create_technology_profile(
        db=session,
        code=profile_code,
        name="React / FastAPI / PostgreSQL",
        version="1.0",
        description="Default web stack.",
        configuration={
            "frontend": {"framework": "react", "language": "typescript"},
            "backend": {"framework": "fastapi", "language": "python"},
            "database": {"engine": "postgresql"},
            "api": {"style": "rest"},
        },
    )
    await template_profile_service.associate_profile_with_template(
        db=session, template_id=template.id, profile_id=profile.id
    )
    return template, profile


# ---------------------------------------------------------------------------
# ApplicationTemplate
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_template_create_with_code_version_and_configuration():
    """A template is created with a stable code, version, configuration and
    defaults to ACTIVE; timestamps are populated."""
    async with async_session_maker() as session:
        template = await template_profile_service.create_template(
            db=session,
            code="disaster-response-web",
            name="Disaster Response Web",
            version="1.0",
            description="Reusable disaster response web archetype.",
            configuration={"structure": {"layers": ["web", "api", "data"]}},
        )
        assert template.id is not None
        assert template.code == "disaster-response-web"
        assert template.name == "Disaster Response Web"
        assert template.version == "1.0"
        assert template.description == "Reusable disaster response web archetype."
        assert template.configuration == {"structure": {"layers": ["web", "api", "data"]}}
        assert template.status == "ACTIVE"
        assert template.created_at is not None
        assert template.updated_at is not None


@pytest.mark.anyio
async def test_template_duplicate_code_version_rejected():
    """The same code+version is rejected by the service and the DB;
    the same code with a different version is allowed."""
    repo = ApplicationTemplateRepository()
    async with async_session_maker() as session:
        await template_profile_service.create_template(
            db=session, code="emergency-communication", name="Comms", version="1.0"
        )
        with pytest.raises(TemplateCodeVersionExistsError):
            await template_profile_service.create_template(
                db=session, code="emergency-communication", name="Comms", version="1.0"
            )
        await session.rollback()

        # A new version of the same code is a distinct definition.
        v2 = await template_profile_service.create_template(
            db=session, code="emergency-communication", name="Comms", version="2.0"
        )
        assert v2.id is not None

        # DB-level uniqueness: repo directly inserts a duplicate code/version.
        with pytest.raises(IntegrityError):
            await repo.create(db=session, code="emergency-communication",
                              name="Comms", version="2.0")
        await session.rollback()


@pytest.mark.anyio
async def test_template_configuration_validity():
    """Malformed or non-serializable template configuration is rejected."""
    async with async_session_maker() as session:
        with pytest.raises(InvalidConfigurationError):
            await template_profile_service.create_template(
                db=session, code="bad-config", name="Bad", version="1.0",
                configuration=["not", "a", "dict"],
            )
        await session.rollback()

        with pytest.raises(InvalidConfigurationError):
            await template_profile_service.create_template(
                db=session, code="bad-config", name="Bad", version="1.0",
                configuration={"structure": {"layers": {"web"}}},
            )
        await session.rollback()

        # Template config is optional metadata: None is accepted.
        t = await template_profile_service.create_template(
            db=session, code="no-config", name="No config", version="1.0"
        )
        assert t.configuration is None


@pytest.mark.anyio
async def test_template_configuration_rejects_secrets():
    """Configuration must never store secrets at any nesting depth."""
    async with async_session_maker() as session:
        with pytest.raises(InvalidConfigurationError):
            await template_profile_service.create_template(
                db=session, code="leaky", name="Leaky", version="1.0",
                configuration={"structure": {"api_key": "sk-123"}},
            )
        await session.rollback()

        with pytest.raises(InvalidConfigurationError):
            await template_profile_service.create_template(
                db=session, code="leaky", name="Leaky", version="1.0",
                configuration={"structure": {"credentials": {"password": "hunter2"}}},
            )
        await session.rollback()


@pytest.mark.anyio
async def test_template_status_active_inactive_and_list_active():
    """ACTIVE templates are available; INACTIVE templates are excluded from
    list_active; invalid statuses are rejected by service and DB."""
    repo = ApplicationTemplateRepository()
    async with async_session_maker() as session:
        active = await template_profile_service.create_template(
            db=session, code="resource-management", name="Resources", version="1.0"
        )
        inactive = await template_profile_service.create_template(
            db=session, code="incident-management", name="Incidents", version="1.0",
            status="INACTIVE",
        )
        assert inactive.status == "INACTIVE"

        listed = await repo.list_active(session)
        assert {t.id for t in listed} == {active.id}
        assert all(t.status == "ACTIVE" for t in listed)

        with pytest.raises(InvalidStatusError):
            await template_profile_service.create_template(
                db=session, code="bad-status", name="Bad", version="1.0",
                status="PUBLISHED",
            )
        await session.rollback()

        active.status = "PUBLISHED"
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


# ---------------------------------------------------------------------------
# TechnologyProfile
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_technology_profile_create_with_configuration():
    """A technology profile is created with a stable code, version and an
    inert technology-selection configuration."""
    async with async_session_maker() as session:
        profile = await template_profile_service.create_technology_profile(
            db=session,
            code="react-fastapi-postgresql",
            name="React / FastAPI / PostgreSQL",
            version="1.0",
            description="Standard web stack.",
            configuration={
                "frontend": {"framework": "react", "language": "typescript"},
                "backend": {"framework": "fastapi", "language": "python"},
                "database": {"engine": "postgresql"},
                "api": {"style": "rest"},
            },
        )
        assert profile.id is not None
        assert profile.code == "react-fastapi-postgresql"
        assert profile.version == "1.0"
        assert profile.configuration["frontend"]["framework"] == "react"
        assert profile.configuration["api"]["style"] == "rest"
        assert profile.status == "ACTIVE"
        assert profile.created_at is not None


@pytest.mark.anyio
async def test_technology_profile_duplicate_code_version_rejected():
    """The same profile code+version is rejected twice."""
    repo = TechnologyProfileRepository()
    async with async_session_maker() as session:
        await template_profile_service.create_technology_profile(
            db=session, code="vue-node-mongo", name="Stack", version="1.0",
            configuration={"frontend": {"framework": "vue"}},
        )
        with pytest.raises(TechnologyProfileCodeVersionExistsError):
            await template_profile_service.create_technology_profile(
                db=session, code="vue-node-mongo", name="Stack", version="1.0",
                configuration={"frontend": {"framework": "vue"}},
            )
        await session.rollback()

        # DB-level uniqueness: repo directly inserts a duplicate code/version.
        with pytest.raises(IntegrityError):
            await repo.create(db=session, code="vue-node-mongo", name="Stack",
                              version="1.0",
                              configuration={"frontend": {"framework": "vue"}})
        await session.rollback()


@pytest.mark.anyio
async def test_technology_profile_configuration_structure_required():
    """A profile must describe at least one technology section."""
    async with async_session_maker() as session:
        with pytest.raises(InvalidConfigurationError):
            await template_profile_service.create_technology_profile(
                db=session, code="empty-stack", name="Empty", version="1.0",
                configuration=None,
            )
        await session.rollback()

        with pytest.raises(InvalidConfigurationError):
            await template_profile_service.create_technology_profile(
                db=session, code="empty-stack", name="Empty", version="1.0",
                configuration={},
            )
        await session.rollback()

        with pytest.raises(InvalidConfigurationError):
            await template_profile_service.create_technology_profile(
                db=session, code="notobject-stack", name="Scalar", version="1.0",
                configuration="react",
            )
        await session.rollback()


@pytest.mark.anyio
async def test_technology_profile_no_secret_behavior():
    """Profile configuration must not contain secrets, even nested."""
    async with async_session_maker() as session:
        with pytest.raises(InvalidConfigurationError):
            await template_profile_service.create_technology_profile(
                db=session, code="leaky-stack", name="Leaky", version="1.0",
                configuration={"database": {"engine": "postgresql",
                                            "password": "secretdb"}},
            )
        await session.rollback()

        with pytest.raises(InvalidConfigurationError):
            await template_profile_service.create_technology_profile(
                db=session, code="leaky-stack", name="Leaky", version="1.0",
                configuration={"api_key": "sk-123"},
            )
        await session.rollback()

        with pytest.raises(InvalidConfigurationError):
            await template_profile_service.create_technology_profile(
                db=session, code="leaky-stack", name="Leaky", version="1.0",
                configuration={"runtimes": [{"name": "python", "token": "abc"}]},
            )
        await session.rollback()


@pytest.mark.anyio
async def test_technology_profile_list_active():
    """list_active only returns ACTIVE profiles."""
    repo = TechnologyProfileRepository()
    async with async_session_maker() as session:
        await template_profile_service.create_technology_profile(
            db=session, code="stack-a", name="Stack A", version="1.0",
            configuration={"backend": {"language": "python"}},
        )
        await template_profile_service.create_technology_profile(
            db=session, code="stack-b", name="Stack B", version="1.0",
            configuration={"backend": {"language": "node"}},
            status="INACTIVE",
        )
        listed = await repo.list_active(session)
        assert len(listed) == 1
        assert listed[0].code == "stack-a"


# ---------------------------------------------------------------------------
# Template <-> Profile association (many-to-many)
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_template_profile_many_to_many_association():
    """A template supports multiple profiles and lists them."""
    async with async_session_maker() as session:
        template, prof_a = await _seed_linked_definition(session)

        prof_b = await template_profile_service.create_technology_profile(
            db=session, code="react-node-postgresql", name="React / Node / PG",
            version="1.0",
            configuration={
                "frontend": {"framework": "react", "language": "typescript"},
                "backend": {"runtime": "node", "framework": "express"},
                "database": {"engine": "postgresql"},
            },
        )
        await template_profile_service.associate_profile_with_template(
            db=session, template_id=template.id, profile_id=prof_b.id
        )
        profiles = await template_profile_service.list_profiles_for_template(
            db=session, template_id=template.id
        )
        assert {p.id for p in profiles} == {prof_a.id, prof_b.id}

        # Back-reference from each profile resolves to the template.
        stmt = (
            select(TechnologyProfile)
            .where(TechnologyProfile.id == prof_a.id)
            .options(selectinload(TechnologyProfile.application_templates))
        )
        fetched = (await session.execute(stmt)).scalars().first()
        assert {t.id for t in fetched.application_templates} == {template.id}


@pytest.mark.anyio
async def test_template_profile_association_validation():
    """Association rejects nonexistent or unavailable definitions and is
    idempotent for an existing link."""
    repo = ApplicationTemplateRepository()
    async with async_session_maker() as session:
        template, profile = await _seed_linked_definition(session)
        # Capture UUIDs up front: session.rollback() expires loaded objects and
        # accessing attributes afterwards would trigger an async lazy load.
        template_id, profile_id = template.id, profile.id

        with pytest.raises(TemplateServiceNotFoundError):
            await template_profile_service.associate_profile_with_template(
                db=session, template_id=uuid.uuid4(), profile_id=profile_id
            )
        await session.rollback()

        with pytest.raises(ProfileServiceNotFoundError):
            await template_profile_service.associate_profile_with_template(
                db=session, template_id=template_id, profile_id=uuid.uuid4()
            )
        await session.rollback()

        assert await repo.profile_is_associated(
            db=session, template_id=template_id, profile_id=profile_id
        ) is True
        stmt = select(application_template_profiles)
        row_count = len((await session.execute(stmt)).all())
        assert row_count == 1

        # Re-associating the same pair is idempotent (still one link row).
        await template_profile_service.associate_profile_with_template(
            db=session, template_id=template_id, profile_id=profile_id
        )
        row_count = len((await session.execute(select(application_template_profiles))).all())
        assert row_count == 1


@pytest.mark.anyio
async def test_template_profile_association_requires_active_definitions():
    """Inactive definitions cannot be linked at the M2M level."""
    async with async_session_maker() as session:
        template = await template_profile_service.create_template(
            db=session, code="t-inactive", name="T", version="1.0"
        )
        profile = await template_profile_service.create_technology_profile(
            db=session, code="p-inactive", name="P", version="1.0",
            configuration={"frontend": {"framework": "react"}},
        )
        template.status = "INACTIVE"
        await session.flush()
        with pytest.raises(DefinitionUnavailableError):
            await template_profile_service.associate_profile_with_template(
                db=session, template_id=template.id, profile_id=profile.id
            )
        await session.rollback()


# ---------------------------------------------------------------------------
# Application association
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_application_valid_template_and_profile_association():
    """A valid template/profile pair can be associated with an application."""
    async with async_session_maker() as session:
        user, org, project, arch, plan, app = await _seed_application(session, "A")
        template, profile = await _seed_linked_definition(session)
        project_id, app_id = project.id, app.id

        associated = await application_service.associate_application_definition(
            db=session,
            project_id=project_id,
            application_id=app_id,
            template_id=template.id,
            technology_profile_id=profile.id,
        )
        assert associated.template_id == template.id
        assert associated.technology_profile_id == profile.id
        assert associated.project_id == project_id
        assert associated.status == "DRAFT"


@pytest.mark.anyio
async def test_application_association_nonexistent_template_rejected():
    """A nonexistent template is rejected."""
    async with async_session_maker() as session:
        user, org, project, arch, plan, app = await _seed_application(session, "B")
        template, profile = await _seed_linked_definition(session)

        with pytest.raises(TemplateNotFoundError):
            await application_service.associate_application_definition(
                db=session,
                project_id=project.id,
                application_id=app.id,
                template_id=uuid.uuid4(),
                technology_profile_id=profile.id,
            )
        await session.rollback()


@pytest.mark.anyio
async def test_application_association_nonexistent_profile_rejected():
    """A nonexistent technology profile is rejected."""
    async with async_session_maker() as session:
        user, org, project, arch, plan, app = await _seed_application(session, "C")
        template, profile = await _seed_linked_definition(session)

        with pytest.raises(TechnologyProfileNotFoundError):
            await application_service.associate_application_definition(
                db=session,
                project_id=project.id,
                application_id=app.id,
                template_id=template.id,
                technology_profile_id=uuid.uuid4(),
            )
        await session.rollback()


@pytest.mark.anyio
async def test_application_association_unavailable_definitions_rejected():
    """Inactive templates/profiles cannot be selected by an application."""
    template_repo = ApplicationTemplateRepository()
    profile_repo = TechnologyProfileRepository()
    async with async_session_maker() as session:
        user, org, project, arch, plan, app = await _seed_application(session, "D")
        template, profile = await _seed_linked_definition(session)
        # Capture UUIDs up front: session.rollback() expires loaded objects and
        # accessing attributes afterwards would trigger an async lazy load.
        template_id, profile_id = template.id, profile.id
        project_id, app_id = project.id, app.id

        template.status = "INACTIVE"
        await session.flush()
        with pytest.raises(ApplicationTemplateUnavailableError):
            await application_service.associate_application_definition(
                db=session,
                project_id=project_id,
                application_id=app_id,
                template_id=template_id,
                technology_profile_id=profile_id,
            )
        await session.rollback()

        # Reactivate the template and deactivate the profile instead.
        template = await template_repo.get_by_id(session, template_id)
        template.status = "ACTIVE"
        profile = await profile_repo.get_by_id(session, profile_id)
        profile.status = "INACTIVE"
        await session.flush()
        with pytest.raises(TechnologyProfileUnavailableError):
            await application_service.associate_application_definition(
                db=session,
                project_id=project_id,
                application_id=app_id,
                template_id=template_id,
                technology_profile_id=profile_id,
            )
        await session.rollback()


@pytest.mark.anyio
async def test_application_association_unsupported_pairing_rejected():
    """A profile that is not linked to the template cannot be selected."""
    async with async_session_maker() as session:
        user, org, project, arch, plan, app = await _seed_application(session, "E")
        template = await template_profile_service.create_template(
            db=session, code="t-alone", name="T", version="1.0"
        )
        unrelated = await template_profile_service.create_technology_profile(
            db=session, code="p-alone", name="P", version="1.0",
            configuration={"frontend": {"framework": "vue"}},
        )
        with pytest.raises(TemplateProfileMismatchError):
            await application_service.associate_application_definition(
                db=session,
                project_id=project.id,
                application_id=app.id,
                template_id=template.id,
                technology_profile_id=unrelated.id,
            )
        await session.rollback()


@pytest.mark.anyio
async def test_application_association_from_wrong_project_rejected():
    """The association service path cannot touch an application of another
    project (project isolation is preserved)."""
    repo = ApplicationRepository()
    async with async_session_maker() as session:
        user, org, project, arch, plan, app = await _seed_application(session, "F")
        template, profile = await _seed_linked_definition(session)
        # Capture UUIDs up front: session.rollback() expires loaded objects and
        # accessing attributes afterwards would trigger an async lazy load.
        project_id, app_id = project.id, app.id
        template_id, profile_id = template.id, profile.id

        other_project_id = uuid.uuid4()
        with pytest.raises(ApplicationNotFoundError):
            await application_service.associate_application_definition(
                db=session,
                project_id=other_project_id,
                application_id=app_id,
                template_id=template_id,
                technology_profile_id=profile_id,
            )
        await session.rollback()

        # Ownership is intact: the association never happened.
        fetched = await repo.get_by_id(session, project_id, app_id)
        assert fetched.template_id is None
        await session.rollback()


@pytest.mark.anyio
async def test_application_retains_project_ownership_after_association():
    """After association the application still belongs to its project."""
    repo = ApplicationRepository()
    async with async_session_maker() as session:
        user, org, project, arch, plan, app = await _seed_application(session, "G")
        template, profile = await _seed_linked_definition(session)
        project_id, app_id = project.id, app.id

        await application_service.associate_application_definition(
            db=session,
            project_id=project_id,
            application_id=app_id,
            template_id=template.id,
            technology_profile_id=profile.id,
        )

        fetched = await repo.get_by_id(session, project_id, app_id)
        assert fetched.project_id == project_id
        assert fetched.source_plan_id == plan.id
        assert fetched.template_id == template.id

        # The project-scoped lookup cannot find the app from another project.
        assert await repo.get_by_id(session, uuid.uuid4(), app_id) is None


# ---------------------------------------------------------------------------
# Reusability (global definitions)
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_template_profile_reusable_across_projects():
    """The same global template/profile can back applications in projects
    from different organizations, and the definition is not duplicated."""
    async with async_session_maker() as session:
        user_a, org_a, project_a, arch_a, plan_a, app_a = await _seed_application(
            session, "RA"
        )
        user_b, org_b, project_b, arch_b, plan_b, app_b = await _seed_application(
            session, "RB"
        )
        template, profile = await _seed_linked_definition(session)
        template_id, profile_id = template.id, profile.id

        await application_service.associate_application_definition(
            db=session, project_id=project_a.id, application_id=app_a.id,
            template_id=template_id, technology_profile_id=profile_id,
        )
        await application_service.associate_application_definition(
            db=session, project_id=project_b.id, application_id=app_b.id,
            template_id=template_id, technology_profile_id=profile_id,
        )
        await session.commit()

        repo = ApplicationRepository()
        fa = await repo.get_by_id(session, project_a.id, app_a.id)
        fb = await repo.get_by_id(session, project_b.id, app_b.id)
        assert fa.template_id == template_id
        assert fb.template_id == template_id
        assert fa.technology_profile_id == profile_id
        assert fb.technology_profile_id == profile_id

        # The definition tables hold exactly one copy of each global resource.
        templates = (await session.execute(select(ApplicationTemplate))).scalars().all()
        profiles = (await session.execute(select(TechnologyProfile))).scalars().all()
        assert len(templates) == 1 and templates[0].id == template_id
        assert len(profiles) == 1 and profiles[0].id == profile_id


# ---------------------------------------------------------------------------
# Provenance
# ---------------------------------------------------------------------------

@pytest.mark.anyio
async def test_application_provenance_identifies_template_and_profile_versions():
    """An associated application can identify its template and technology
    profile, including their stable codes and versions, even after reload."""
    async with async_session_maker() as session:
        user, org, project, arch, plan, app = await _seed_application(session, "P")
        template, profile = await _seed_linked_definition(session)
        template_id, profile_id, project_id, app_id = (
            template.id, profile.id, project.id, app.id
        )

        await application_service.associate_application_definition(
            db=session,
            project_id=project_id,
            application_id=app_id,
            template_id=template_id,
            technology_profile_id=profile_id,
        )
        await session.commit()

    # Reload in a fresh session to prove persisted provenance.
    async with async_session_maker() as session:
        stmt = (
            select(Application)
            .where(Application.id == app_id)
            .options(
                selectinload(Application.template),
                selectinload(Application.technology_profile),
            )
        )
        fetched = (await session.execute(stmt)).scalars().first()

        assert fetched.template is not None
        assert fetched.template.id == template_id
        assert fetched.template.code == "incident-management"
        assert fetched.template.version == "1.0"

        assert fetched.technology_profile is not None
        assert fetched.technology_profile.id == profile_id
        assert fetched.technology_profile.code == "react-fastapi-postgresql"
        assert fetched.technology_profile.version == "1.0"

        assert fetched.project_id == project_id
        assert fetched.source_plan_id == plan.id