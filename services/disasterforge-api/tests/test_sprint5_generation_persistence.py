"""
Sprint 5.3D — Application Generation Persistence & Lifecycle Test Suite.

Covers the Sprint 5.3B GenerationSpecification persistence boundary:

    GenerationSpecificationAgent -> GenerationSpecification
        -> ApplicationGenerationService (RUNNING -> GENERATED / FAILED)
        -> application_generations (JSON snapshot + serialized specification)

Out of scope: REST endpoints, scaffolding, filesystem, Gemini.

Covers:
  1.  Model columns, status default / allowed / forbidden values.
  2.  JSON specification storage and JSON round-trip.
  3.  Timestamps and runtime metadata.
  4.  Indexes and the composite (project_id, source_plan_id) foreign key.
  5.  Source plan lifecycle requirement (must be APPROVED).
  6.  Cross-project source plan rejected (service + DB constraint).
  7.  Template / technology profile existence + ACTIVE gating.
  8.  Project isolation of reads.
  9.  Global template/profile reuse across projects.
  10. Lifecycle transitions (RUNNING -> GENERATED/FAILED only).
  11. Completion persists the validated, reconstructable specification.
  12. Failure persistence with scrubbed/safe error messages.
  13. Immutability of terminal records.
  14. Multiple generations and deterministic latest-readback.
  15. Atomicity (no partial mutation on failure).
  16. Secret safety for snapshots, specifications, and error messages.
  17. Agent -> service -> DB round trip via MockProvider (no Gemini).
"""
import json
import uuid

import pytest
from datetime import datetime, timezone

from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app.db.session import async_session_maker
from app.models.user import User
from app.models.organization import Organization
from app.models.project import Project
from app.models.architecture import Architecture
from app.models.plan import ProjectPlan
from app.models.template import ApplicationTemplate, TechnologyProfile
from app.models.application_generation import ApplicationGeneration
from app.repositories.application_generation import (
    ApplicationGenerationRepository,
)
from app.services.application_generation import (
    ApplicationGenerationService,
    GenerationNotFoundError,
    GenerationSnapshotUnsafeError,
    GenerationSpecificationInvalidError,
    GenerationStatusTransitionError,
    GenerationUnsafeErrorMessageError,
    SourcePlanNotApprovedError,
    SourcePlanNotFoundError,
    application_generation_service,
)
from app.services.application import (
    ProjectNotFoundError,
    ApplicationTemplateUnavailableError,
    TechnologyProfileUnavailableError,
)
from app.services.template import TemplateNotFoundError, TechnologyProfileNotFoundError
from app.schemas.generation_specification import GenerationSpecification
from tests.fixtures.generation_fixtures import SPECIFICATION_INPUT, SPECIFICATION_OUTPUT

from ai_engine.agents.generation import GenerationSpecificationAgent
from ai_engine.providers.mock import MockProvider

repo = ApplicationGenerationRepository()
service = ApplicationGenerationService()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _snapshot():
    """Deterministic 5.3B input snapshot (JSON-safe dict, no secrets)."""
    return SPECIFICATION_INPUT.model_dump(mode="json")


def _spec_dict():
    """Canonical valid GenerationSpecification JSON (provider metadata removed)."""
    payload = json.loads(json.dumps(SPECIFICATION_OUTPUT))
    payload.pop("_metadata", None)
    return payload


def _canonical_spec():
    """The exact serialized form the service persists (validated + dumped)."""
    return GenerationSpecification.model_validate(_spec_dict()).model_dump(mode="json")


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


def _template(suffix="", status="ACTIVE"):
    return ApplicationTemplate(
        id=uuid.uuid4(),
        code=f"tpl-{suffix}",
        name=f"Template {suffix}",
        version="1.0",
        description="Template desc",
        configuration={"structure": {"layout": "MODULAR"}},
        status=status,
    )


def _profile(suffix="", status="ACTIVE"):
    return TechnologyProfile(
        id=uuid.uuid4(),
        code=f"profile-{suffix}",
        name=f"Profile {suffix}",
        version="1.0",
        description="Profile desc",
        configuration={"backend": {"language": "generic"}},
        status=status,
    )


async def _seed_project(session, suffix=""):
    """Seed user/org/project and commit. Returns (user, org, project)."""
    user = _user(suffix)
    org = _org(suffix)
    session.add(user)
    session.add(org)
    await session.flush()
    project = _project(org.id, suffix)
    session.add(project)
    await session.flush()
    await session.commit()
    return user, org, project


async def _seed_plan(session, project, user, version=1, status="APPROVED"):
    """Seed an architecture + plan for a project and commit. Returns (arch, plan)."""
    arch = _arch(project.id, user.id, version=version)
    session.add(arch)
    await session.flush()
    plan = _plan(project.id, arch.id, arch.version, user.id, version=version, status=status)
    session.add(plan)
    await session.flush()
    await session.commit()
    return arch, plan


async def _seed_template_profile(session, template_status="ACTIVE", profile_status="ACTIVE", suffix=""):
    """Seed a template + profile and commit. Returns (template, profile)."""
    template = _template(suffix, template_status)
    profile = _profile(suffix, profile_status)
    session.add(template)
    session.add(profile)
    await session.flush()
    await session.commit()
    return template, profile


async def _seed_context(session, suffix="", plan_status="APPROVED",
                        template_status="ACTIVE", profile_status="ACTIVE"):
    user, org, project = await _seed_project(session, suffix)
    arch, plan = await _seed_plan(session, project, user, status=plan_status)
    template, profile = await _seed_template_profile(
        session, template_status, profile_status, suffix
    )
    await session.commit()
    return user, org, project, arch, plan, template, profile


async def _start(session, *, project, plan, template, profile, user, snapshot=None):
    """Start a generation via the service (RUNNING record)."""
    return await service.start_generation(
        db=session,
        project_id=project.id,
        source_plan_id=plan.id,
        template_id=template.id,
        technology_profile_id=profile.id,
        agent_type="GenerationSpecificationAgent",
        agent_version="generation-specification-v1",
        prompt_version="1.0",
        provider="mock",
        model="mock-model",
        user_request=SPECIFICATION_INPUT.user_request,
        input_snapshot=snapshot if snapshot is not None else _snapshot(),
        created_by=user.id,
    )


async def _complete(session, *, project, generation, spec=None, **metadata):
    return await service.complete_generation(
        db=session,
        project_id=project.id,
        generation_id=generation.id,
        specification=spec if spec is not None else _spec_dict(),
        **metadata,
    )


# ===========================================================================
# Model columns, statuses, JSON storage, timestamps
# ===========================================================================

class TestModel:
    @pytest.mark.anyio
    async def test_default_status_is_running(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            assert generation.status == "RUNNING"
            assert generation.id is not None
            assert generation.source_plan_id == plan.id
            assert generation.source_plan_version == plan.version
            assert generation.template_id == template.id
            assert generation.technology_profile_id == profile.id
            assert generation.agent_type == "GenerationSpecificationAgent"
            assert generation.agent_version == "generation-specification-v1"
            assert generation.prompt_version == "1.0"
            assert generation.provider == "mock"
            assert generation.model == "mock-model"

    @pytest.mark.anyio
    async def test_valid_statuses_accepted(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            gen = await _start(session, project=project, plan=plan, template=template,
                               profile=profile, user=user)
            await _complete(session, project=project, generation=gen)
            assert gen.status == "GENERATED"

            second = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            failed = await service.fail_generation(
                db=session,
                project_id=project.id,
                generation_id=second.id,
                error_code="MockFailure",
                error_message="Nothing worked.",
            )
            assert failed.status == "FAILED"

    @pytest.mark.anyio
    async def test_invalid_status_rejected_by_db_constraint(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            bad = ApplicationGeneration(
                project_id=project.id,
                source_plan_id=plan.id,
                source_plan_version=plan.version,
                template_id=template.id,
                technology_profile_id=profile.id,
                status="PUBLISHED",
                agent_type="x",
                agent_version="y",
                prompt_version="z",
                provider="mock",
                model="mock-model",
                user_request="",
                input_snapshot={"project": {}, "requirements": [], "architecture": {},
                                "project_plan": {}, "template": {}, "technology_profile": {}},
            )
            session.add(bad)
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()

    @pytest.mark.anyio
    async def test_specification_json_storage_and_round_trip(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            expected = _canonical_spec()
            completed = await _complete(session, project=project, generation=generation, spec=expected)
            assert completed.status == "GENERATED"
            assert isinstance(completed.specification, dict)
            assert completed.specification == expected
            assert completed.specification["application"]["code"] == "sample-generic-app"

            reconstructed = await application_generation_service.get_specification(
                session, project.id, generation.id
            )
            assert reconstructed.model_dump(mode="json") == expected

    @pytest.mark.anyio
    async def test_timestamps_created_at_and_completed_at(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            started = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            assert started.created_at is not None
            assert started.started_at is not None
            assert started.completed_at is None

            before = datetime.now(timezone.utc)
            completed_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
            done = await service.complete_generation(
                db=session,
                project_id=project.id,
                generation_id=started.id,
                specification=_spec_dict(),
                latency_ms=125,
                input_tokens=300,
                output_tokens=700,
                total_tokens=1000,
                completed_at=completed_at,
            )
            assert done.completed_at.replace(tzinfo=None) == completed_at.replace(tzinfo=None)
            assert done.latency_ms == 125
            assert done.input_tokens == 300
            assert done.output_tokens == 700
            assert done.total_tokens == 1000

    @pytest.mark.anyio
    async def test_indexes_and_composite_fk_created(self):
        async with async_session_maker() as session:

            def _collect(sync_session):
                inspector = inspect(sync_session.connection())
                indexes = {x["name"] for x in inspector.get_indexes("application_generations")}
                fks = {fk["name"] for fk in inspector.get_foreign_keys("application_generations")}
                return indexes, fks

            index_names, fk_names = await session.run_sync(_collect)
            assert "ix_application_generations_project_id" in index_names
            assert "ix_application_generations_source_plan_id" in index_names
            assert "ix_application_generations_template_id" in index_names
            assert "ix_application_generations_technology_profile_id" in index_names
            assert "ix_application_generations_created_by" in index_names

            assert "fk_application_generations_source_plan_project_scope" in fk_names


# ===========================================================================
# Source plan gating
# ===========================================================================

class TestSourcePlanGating:
    @pytest.mark.anyio
    async def test_approved_plan_accepted(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(
                session, plan_status="APPROVED"
            )
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            assert generation.status == "RUNNING"
            assert generation.source_plan_id == plan.id

    @pytest.mark.anyio
    @pytest.mark.parametrize("plan_status", ["DRAFT", "IN_REVIEW", "REJECTED"])
    async def test_non_approved_plan_rejected(self, plan_status):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(
                session, plan_status=plan_status
            )
            with pytest.raises(SourcePlanNotApprovedError):
                await _start(
                    session, project=project, plan=plan, template=template,
                    profile=profile, user=user,
                )

    @pytest.mark.anyio
    async def test_nonexistent_plan_rejected(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            with pytest.raises(SourcePlanNotFoundError):
                await service.start_generation(
                    db=session,
                    project_id=project.id,
                    source_plan_id=uuid.uuid4(),
                    template_id=template.id,
                    technology_profile_id=profile.id,
                    agent_type="A",
                    agent_version="v",
                    prompt_version="p",
                    provider="mock",
                    model="mock-model",
                    input_snapshot=_snapshot(),
                )

    @pytest.mark.anyio
    async def test_foreign_project_plan_rejected_by_service(self):
        async with async_session_maker() as session:
            owner_user, org, owner_project, arch_a, owner_plan, template, profile = (
                await _seed_context(session, "A")
            )
            _user_b, _org_b, other_project, arch_b, other_plan, template_b, profile_b = (
                await _seed_context(session, "B")
            )
            with pytest.raises(SourcePlanNotFoundError):
                await _start(
                    session, project=owner_project, plan=other_plan,
                    template=template, profile=profile, user=owner_user,
                )

    @pytest.mark.anyio
    async def test_foreign_project_source_plan_rejected_at_db_constraint(self):
        async with async_session_maker() as session:
            user_a, org_a, project_a, arch_a, plan_a, template, profile = (
                await _seed_context(session, "A")
            )
            user_b, org_b, project_b, arch_b, plan_b, template_b, profile_b = (
                await _seed_context(session, "B")
            )
            with pytest.raises(IntegrityError):
                await repo.create(
                    db=session,
                    project_id=project_a.id,
                    source_plan_id=plan_b.id,
                    source_plan_version=plan_b.version,
                    template_id=template.id,
                    technology_profile_id=profile.id,
                    agent_type="A",
                    agent_version="v",
                    prompt_version="p",
                    provider="mock",
                    model="mock-model",
                    user_request="",
                    input_snapshot=_snapshot(),
                )
            await session.rollback()

    @pytest.mark.anyio
    async def test_nonexistent_project_rejected(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            with pytest.raises(ProjectNotFoundError):
                await service.start_generation(
                    db=session,
                    project_id=uuid.uuid4(),
                    source_plan_id=plan.id,
                    template_id=template.id,
                    technology_profile_id=profile.id,
                    agent_type="A",
                    agent_version="v",
                    prompt_version="p",
                    provider="mock",
                    model="mock-model",
                    input_snapshot=_snapshot(),
                )


# ===========================================================================
# Template / technology profile gating
# ===========================================================================

class TestTemplateProfileGating:
    @pytest.mark.anyio
    async def test_active_template_and_profile_accepted(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(
                session, template_status="ACTIVE", profile_status="ACTIVE"
            )
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            assert generation.template_id == template.id
            assert generation.technology_profile_id == profile.id

    @pytest.mark.anyio
    async def test_nonexistent_template_rejected(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            with pytest.raises(TemplateNotFoundError):
                await service.start_generation(
                    db=session,
                    project_id=project.id,
                    source_plan_id=plan.id,
                    template_id=uuid.uuid4(),
                    technology_profile_id=profile.id,
                    agent_type="A",
                    agent_version="v",
                    prompt_version="p",
                    provider="mock",
                    model="mock-model",
                    input_snapshot=_snapshot(),
                )

    @pytest.mark.anyio
    async def test_inactive_template_rejected(self):
        async with async_session_maker() as session:
            ctx = await _seed_context(
                session, "X", template_status="INACTIVE", profile_status="ACTIVE"
            )
            user, org, project, arch, plan, template, profile = ctx
            with pytest.raises(ApplicationTemplateUnavailableError):
                await _start(
                    session, project=project, plan=plan, template=template,
                    profile=profile, user=user,
                )

    @pytest.mark.anyio
    async def test_nonexistent_profile_rejected(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            with pytest.raises(TechnologyProfileNotFoundError):
                await service.start_generation(
                    db=session,
                    project_id=project.id,
                    source_plan_id=plan.id,
                    template_id=template.id,
                    technology_profile_id=uuid.uuid4(),
                    agent_type="A",
                    agent_version="v",
                    prompt_version="p",
                    provider="mock",
                    model="mock-model",
                    input_snapshot=_snapshot(),
                )

    @pytest.mark.anyio
    async def test_inactive_profile_rejected(self):
        async with async_session_maker() as session:
            ctx = await _seed_context(
                session, "X", template_status="ACTIVE", profile_status="INACTIVE"
            )
            user, org, project, arch, plan, template, profile = ctx
            with pytest.raises(TechnologyProfileUnavailableError):
                await _start(
                    session, project=project, plan=plan, template=template,
                    profile=profile, user=user,
                )

    @pytest.mark.anyio
    async def test_global_template_profile_reusable_across_projects(self):
        async with async_session_maker() as session:
            user_a, org_a, project_a, arch_a, plan_a, template, profile = (
                await _seed_context(session, "A")
            )
            user_b, org_b, project_b, arch_b, plan_b, template_b, profile_b = (
                await _seed_context(session, "B")
            )
            gen_a = await _start(
                session, project=project_a, plan=plan_a, template=template,
                profile=profile, user=user_a,
            )
            gen_b = await service.start_generation(
                db=session,
                project_id=project_b.id,
                source_plan_id=plan_b.id,
                template_id=template.id,
                technology_profile_id=profile.id,
                agent_type="A",
                agent_version="v",
                prompt_version="p",
                provider="mock",
                model="mock-model",
                input_snapshot=_snapshot(),
            )
            assert gen_a.template_id == gen_b.template_id == template.id


# ===========================================================================
# Project isolation
# ===========================================================================

class TestProjectIsolation:
    @pytest.mark.anyio
    async def test_get_and_list_are_project_scoped(self):
        async with async_session_maker() as session:
            user_a, org_a, project_a, arch_a, plan_a, template, profile = (
                await _seed_context(session, "A")
            )
            user_b, org_b, project_b, arch_b, plan_b, template_b, profile_b = (
                await _seed_context(session, "B")
            )
            gen_a = await _start(
                session, project=project_a, plan=plan_a, template=template,
                profile=profile, user=user_a,
            )
            await _complete(session, project=project_a, generation=gen_a)

            other_plan_b = await service.start_generation(
                db=session,
                project_id=project_b.id,
                source_plan_id=plan_b.id,
                template_id=template.id,
                technology_profile_id=profile.id,
                agent_type="A",
                agent_version="v",
                prompt_version="p",
                provider="mock",
                model="mock-model",
                input_snapshot=_snapshot(),
            )

            # Project A sees only its own.
            assert await service.get_generation(session, project_a.id, gen_a.id) is not None
            assert len(await service.list_generations(session, project_a.id)) == 1

            # Project B cannot see A's record (service-level isolation).
            with pytest.raises(GenerationNotFoundError):
                await service.get_generation(session, project_b.id, gen_a.id)
            assert await repo.get_by_id(session, project_b.id, gen_a.id) is None
            b_list = await service.list_generations(session, project_b.id)
            assert len(b_list) == 1
            assert b_list[0].id == other_plan_b.id

    @pytest.mark.anyio
    async def test_latest_generation_deterministic(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            g1 = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user, snapshot=_snapshot(),
            )
            await _complete(
                session, project=project, generation=g1,
                spec={**_spec_dict(), "application": {**_spec_dict()["application"], "code": "one"}},
            )
            g2 = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user, snapshot=_snapshot(),
            )
            latest = await service.get_latest_generation(session, project.id)
            assert latest.id == g2.id
            all_gens = await service.list_generations(session, project.id)
            assert [g.id for g in all_gens] == [g2.id, g1.id]

    @pytest.mark.anyio
    async def test_multiple_generations_allowed_and_independently_readable(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            specs = [_spec_dict(), _spec_dict()]
            specs[0]["application"] = {**specs[0]["application"], "code": "alpha"}
            specs[1]["application"] = {**specs[1]["application"], "code": "beta"}

            g1 = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            await _complete(session, project=project, generation=g1, spec=specs[0])
            g2 = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            await _complete(session, project=project, generation=g2, spec=specs[1])

            between = await service.get_generation(session, project.id, g1.id)
            assert between.specification["application"]["code"] == "alpha"
            assert await service.get_generation(session, project.id, g2.id) is not None
            assert len(await service.list_generations(session, project.id)) == 2

            # Moderating: altering one record never alters the other.
            between.specification = {"replacement": True}
            await session.flush()
            g2_reload = await service.get_generation(session, project.id, g2.id)
            assert g2_reload.specification["application"]["code"] == "beta"


# ===========================================================================
# Lifecycle transitions
# ===========================================================================

class TestLifecycle:
    @pytest.mark.anyio
    async def test_complete_is_authoritative_and_sets_specification(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            completed = await _complete(session, project=project, generation=generation)
            assert completed.status == "GENERATED"
            assert completed.specification == _canonical_spec()

    @pytest.mark.anyio
    async def test_fail_makes_terminal_record(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            failed = await service.fail_generation(
                db=session,
                project_id=project.id,
                generation_id=generation.id,
                error_code="GenerationProviderError",
                error_message="Provider timed out.",
            )
            assert failed.status == "FAILED"
            assert failed.error_code == "GenerationProviderError"
            assert failed.error_message == "Provider timed out."
            assert failed.completed_at is not None
            assert failed.specification is None

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "operation, from_status",
        [
            ("complete", "GENERATED"),
            ("fail", "GENERATED"),
            ("complete", "FAILED"),
            ("fail", "FAILED"),
        ],
    )
    async def test_terminal_records_reject_all_transitions(self, operation, from_status):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            if from_status == "GENERATED":
                await _complete(session, project=project, generation=generation)
            else:
                await service.fail_generation(
                    db=session, project_id=project.id,
                    generation_id=generation.id,
                    error_code="E", error_message="msg",
                )
            with pytest.raises(GenerationStatusTransitionError):
                if operation == "complete":
                    await _complete(session, project=project, generation=generation)
                else:
                    await service.fail_generation(
                        db=session, project_id=project.id,
                        generation_id=generation.id,
                        error_code="E2", error_message="msg2",
                    )

    @pytest.mark.anyio
    async def test_missing_generation_rejected(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            with pytest.raises(GenerationNotFoundError):
                await _complete(
                    session, project=project, generation=ApplicationGeneration(id=uuid.uuid4()),
                )


# ===========================================================================
# Completion persistence
# ===========================================================================

class TestCompletion:
    @pytest.mark.anyio
    async def test_provenance_and_input_snapshot_preserved(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            snapshot = _snapshot()
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user, snapshot=snapshot,
            )
            await _complete(session, project=project, generation=generation)

            stored = await service.get_generation(session, project.id, generation.id)
            assert stored.source_plan_id == plan.id
            assert stored.source_plan_version == plan.version
            assert stored.template_id == template.id
            assert stored.technology_profile_id == profile.id
            assert stored.created_by == user.id
            assert stored.input_snapshot == snapshot
            assert stored.user_request == SPECIFICATION_INPUT.user_request
            assert stored.specification == _canonical_spec()
            # The snapshot contains user_request (Step 9 requirement).
            assert stored.input_snapshot["user_request"] == SPECIFICATION_INPUT.user_request


# ===========================================================================
# Failure persistence
# ===========================================================================

class TestFailure:
    @pytest.mark.anyio
    async def test_exception_derived_failure_is_safe_and_scrubbed(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            secret = "SUPER_SECRET_VALUE_123"
            exc = RuntimeError(f"Connection refused; api_key={secret} header=Bearer TOK")
            failed = await service.fail_generation_from_exception(
                db=session, project_id=project.id,
                generation_id=generation.id, exc=exc,
            )
            assert failed.status == "FAILED"
            assert failed.error_code == "RuntimeError"
            assert secret not in (failed.error_message or "")
            assert "Connection refused" in failed.error_message

    @pytest.mark.anyio
    async def test_stack_trace_message_rejected(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            trace = (
                "Traceback (most recent call last):\n"
                '  File "/app/services/plan.py", line 60, in generate\n'
                "    raise ValueError('boom')"
            )
            with pytest.raises(GenerationUnsafeErrorMessageError):
                await service.fail_generation(
                    db=session, project_id=project.id,
                    generation_id=generation.id,
                    error_code="ValueError",
                    error_message=trace,
                )
            # Nothing was partially mutated.
            reloaded = await service.get_generation(session, project.id, generation.id)
            assert reloaded.status == "RUNNING"
            assert reloaded.error_code is None
            assert reloaded.error_message is None

    @pytest.mark.anyio
    async def test_unsafe_failure_no_partial_mutation(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            with pytest.raises(GenerationUnsafeErrorMessageError):
                await service.fail_generation(
                    db=session, project_id=project.id,
                    generation_id=generation.id,
                    error_code="E",
                    error_message="authorization: Bearer sk-9876543210abcdef",
                )
            reloaded = await service.get_generation(session, project.id, generation.id)
            assert reloaded.status == "RUNNING"
            assert reloaded.completed_at is None


# ===========================================================================
# Immutability & atomicity
# ===========================================================================

class TestImmutabilityAtomicity:
    @pytest.mark.anyio
    async def test_generated_specification_immutable(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            spec = _canonical_spec()
            await _complete(session, project=project, generation=generation, spec=spec)
            fresh_spec = _spec_dict()
            fresh_spec["modules"] = []

            with pytest.raises(GenerationStatusTransitionError):
                await service.complete_generation(
                    db=session, project_id=project.id,
                    generation_id=generation.id,
                    specification=fresh_spec,
                )
            unchanged = await service.get_generation(session, project.id, generation.id)
            assert unchanged.status == "GENERATED"
            assert unchanged.specification == spec

    @pytest.mark.anyio
    async def test_failed_audit_remains_intact(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            await service.fail_generation(
                db=session, project_id=project.id, generation_id=generation.id,
                error_code="FirstError", error_message="First message.",
            )
            with pytest.raises(GenerationStatusTransitionError):
                await service.fail_generation(
                    db=session, project_id=project.id, generation_id=generation.id,
                    error_code="SecondError", error_message="Second message.",
                )
            reloaded = await service.get_generation(session, project.id, generation.id)
            assert reloaded.error_code == "FirstError"
            assert reloaded.error_message == "First message."

    @pytest.mark.anyio
    async def test_invalid_completion_no_partial_mutation(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            invalid = dict(_spec_dict())
            invalid["modules"] = [
                {"code": "core", "name": "Core"},
                {"code": "core", "name": "Duplicate Core"},
            ]
            with pytest.raises(GenerationSpecificationInvalidError):
                await _complete(session, project=project, generation=generation, spec=invalid)
            reloaded = await service.get_generation(session, project.id, generation.id)
            assert reloaded.status == "RUNNING"
            assert reloaded.specification is None
            assert reloaded.completed_at is None

    @pytest.mark.anyio
    async def test_rejected_start_creates_no_orphan_record(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(
                session, plan_status="DRAFT"
            )
            with pytest.raises(SourcePlanNotApprovedError):
                await _start(
                    session, project=project, plan=plan, template=template,
                    profile=profile, user=user,
                )
            assert await service.list_generations(session, project.id) == []


# ===========================================================================
# Secret safety
# ===========================================================================

class TestSecretSafety:
    @pytest.mark.anyio
    async def test_secret_bearing_snapshot_rejected(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            bad = _snapshot()
            bad["credentials"] = {"database_password": "hunter2"}
            with pytest.raises(GenerationSnapshotUnsafeError):
                await _start(
                    session, project=project, plan=plan, template=template,
                    profile=profile, user=user, snapshot=bad,
                )
            assert await service.list_generations(session, project.id) == []

    @pytest.mark.anyio
    async def test_secret_bearing_specification_rejected(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            bad = _spec_dict()
            bad["artifacts"][0]["configuration"] = {"api_key": "sk-12345"}
            with pytest.raises(GenerationSpecificationInvalidError):
                await _complete(session, project=project, generation=generation, spec=bad)
            reloaded = await service.get_generation(session, project.id, generation.id)
            assert reloaded.status == "RUNNING"
            assert reloaded.specification is None

    @pytest.mark.anyio
    async def test_never_persists_agent_internal_metadata(self):
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)
            generation = await _start(
                session, project=project, plan=plan, template=template,
                profile=profile, user=user,
            )
            await _complete(
                session, project=project, generation=generation,
                spec=json.loads(json.dumps(SPECIFICATION_OUTPUT)),
            )
            stored = await service.get_generation(session, project.id, generation.id)
            dumped = json.dumps(stored.specification)
            assert "_metadata" not in dumped
            assert "SUPER_SECRET" not in dumped
            assert "token" not in dumped.lower()


# ===========================================================================
# Agent -> Service -> DB round trip (Sprint 5.3B -> 5.3D)
# ===========================================================================

class TestMockAgentPipeline:
    @pytest.mark.anyio
    async def test_agent_pipeline_round_trip_with_mock_provider(self):
        """Agent (5.3B) -> GenerationSpecification -> service start -> agent
        execute -> complete -> JSON persistence -> reconstructable readback."""
        async with async_session_maker() as session:
            user, org, project, arch, plan, template, profile = await _seed_context(session)

            provider = MockProvider(mode="CANONICAL")
            agent = GenerationSpecificationAgent(provider=provider)
            snapshot = _snapshot()

            started = await service.start_generation(
                db=session,
                project_id=project.id,
                source_plan_id=plan.id,
                template_id=template.id,
                technology_profile_id=profile.id,
                agent_type=agent.identity.name,
                agent_version=agent.agent_version,
                prompt_version=agent.prompt_version,
                provider="mock",
                model="mock-model",
                user_request=SPECIFICATION_INPUT.user_request,
                input_snapshot=snapshot,
                created_by=user.id,
            )
            assert started.status == "RUNNING"

            spec = await agent.execute(SPECIFICATION_INPUT)
            assert isinstance(spec, GenerationSpecification)

            completed = await service.complete_generation(
                db=session,
                project_id=project.id,
                generation_id=started.id,
                specification=spec,
                latency_ms=80,
                input_tokens=300,
                output_tokens=700,
                total_tokens=1000,
                provider="mock",
                model="mock-model",
            )
            assert completed.status == "GENERATED"

            persisted_spec = completed.specification
            assert isinstance(persisted_spec, dict)
            assert persisted_spec == spec.model_dump(mode="json")

            reconstructed = await service.get_specification(session, project.id, started.id)
            assert reconstructed.model_dump(mode="json") == spec.model_dump(mode="json")
            assert reconstructed.traceability.requirement_codes
            assert reconstructed.template_provenance.template_code == "generic-backend-app"

            # Metadata recorded on the record, never inside the specification.
            assert completed.latency_ms == 80
            assert completed.input_tokens == 300
            assert completed.output_tokens == 700
            assert completed.total_tokens == 1000
            assert completed.agent_version == "generation-specification-v1"
            assert completed.prompt_version == "1.0"
            assert completed.provider == "mock"
            assert completed.model == "mock-model"