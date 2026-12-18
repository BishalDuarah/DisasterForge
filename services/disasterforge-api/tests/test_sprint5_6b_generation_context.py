"""
Sprint 5.6B — Authoritative Generation Context Assembly test suite.

Verifies ``GenerationContextService.assemble`` (app/services/generation_context.py):

  A.  Happy-path: every source category appears only from the project's own
      approved records.
  B.  Agent-input compatibility: ``context.to_agent_input()`` yields a valid
      ``GenerationSpecificationInput`` matching the canonical fixture shape.
  C.  Determinism: identical authoritative DB state yields identical contexts.
  D.  Requirement approval filtering: DRAFT/REJECTED never surface.
  E.  Architecture approval gating: only the approved architecture pinned by
      the source plan is accepted.
  F.  Plan approval gating: only approved source plans are accepted.
  G.  Cross-project isolation: another project's plan/requirements/architecture
      never leak into the context.
  H.  Template/profile availability: only existing, ACTIVE records are accepted.
  I.  Missing-source errors are distinct and precise.
  J.  Read-only behavior: assembly never mutates or creates records.
  K.  No LLM/agent invocation during assembly.
  L.  No filesystem / scaffolding usage (runtime + source inspection).
  M.  Secret safety: serialized context contains no secret material.

Out of scope: REST, agents, scaffolding, persistence writes, migrations.
"""
from __future__ import annotations

import ast
import inspect
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import func, select

from ai_engine.agents.generation import (
    ArchitectureSnapshot,
    GenerationSpecificationAgent,
    GenerationSpecificationInput,
    ProjectContextSnapshot,
    ProjectPlanSnapshot,
    RequirementSnapshot,
    TechnologyProfileSnapshot,
    TemplateSnapshot,
)
from app.db.session import async_session_maker
from app.models.architecture import (
    Architecture,
    ArchitectureApi,
    ArchitectureComponent,
    ArchitectureDataEntity,
    ArchitectureDecision,
    ComponentRelationship,
)
from app.models.application import (
    Application,
    ApplicationArtifact,
    ApplicationModule,
)
from app.models.application_generation import ApplicationGeneration
from app.models.organization import Organization
from app.models.plan import (
    ProjectEpic,
    ProjectMilestone,
    ProjectPlan,
    ProjectTask,
    ProjectTaskDependency,
)
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.template import ApplicationTemplate, TechnologyProfile
from app.models.user import User
from app.services import generation_context as gen_context_module
from app.services.generation_context import (
    GenerationArchitectureUnavailableError,
    GenerationContextAssemblyError,
    GenerationContextError,
    GenerationProjectNotFoundError,
    GenerationRequirementsUnavailableError,
    GenerationSourcePlanNotApprovedError,
    GenerationSourcePlanNotFoundError,
    GenerationTechnologyProfileUnavailableError,
    GenerationTemplateUnavailableError,
    GenerationContextService,
    generation_context_service,
)
from app.services.generation_orchestrator import GenerationRequest

# Canonical fixture used to cross-check agent-input shape compatibility.
from tests.fixtures.generation_fixtures import SPECIFICATION_INPUT


# =====================================================================
# Seed builders — deterministic
# =====================================================================

def _user(suffix: str = "") -> User:
    return User(
        id=uuid.uuid4(),
        name=f"User{suffix}",
        email=f"user{suffix}@test.com",
        password_hash="hash",
        is_active=True,
    )


def _org(suffix: str = "") -> Organization:
    return Organization(id=uuid.uuid4(), name=f"Org{suffix}")


def _project(org_id: uuid.UUID, suffix: str = "") -> Project:
    return Project(
        id=uuid.uuid4(),
        name=f"Project{suffix}",
        description="Project description",
        disaster_type="flood",
        organization_id=org_id,
    )


def _req(
    project_id: uuid.UUID,
    code: str,
    status: str = "APPROVED",
    req_type: str = "FUNCTIONAL",
) -> Requirement:
    return Requirement(
        id=uuid.uuid4(),
        project_id=project_id,
        requirement_code=code,
        title=f"Requirement {code}",
        description=f"Requirement {code} description",
        requirement_type=req_type,
        priority="HIGH",
        source="HUMAN_CREATED",
        status=status,
    )


def _arch(
    project_id: uuid.UUID,
    user_id: uuid.UUID,
    version: int = 1,
    status: str = "APPROVED",
) -> Architecture:
    return Architecture(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title="Arch",
        architecture_style="MODULAR_MONOLITH",
        description="Core arch",
        status=status,
        source="AI_GENERATED",
        created_by=user_id,
    )


def _comp(arch_id: uuid.UUID, code: str) -> ArchitectureComponent:
    return ArchitectureComponent(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        component_code=code,
        name=f"Component {code}",
        component_type="BACKEND",
        description=f"Component {code} description",
        responsibilities=[f"r-{code}"],
        technology="python",
        source="AI_GENERATED",
    )


def _rel(
    arch_id: uuid.UUID,
    source_id: uuid.UUID,
    target_id: uuid.UUID,
    rel_type: str = "CALLS",
) -> ComponentRelationship:
    return ComponentRelationship(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        source_component_id=source_id,
        target_component_id=target_id,
        relationship_type=rel_type,
        description="Relationship description",
    )


def _entity(arch_id: uuid.UUID, code: str) -> ArchitectureDataEntity:
    return ArchitectureDataEntity(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        entity_code=code,
        name=f"Entity {code}",
        description=f"Entity {code} description",
        attributes={"id": "UUID"},
        source="AI_GENERATED",
    )


def _api(arch_id: uuid.UUID, code: str) -> ArchitectureApi:
    return ArchitectureApi(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        api_code=code,
        name=f"API {code}",
        method="POST",
        path=f"/api/{code.lower()}",
        description=f"API {code} description",
        authentication_required=False,
        source="AI_GENERATED",
    )


def _decision(arch_id: uuid.UUID, code: str) -> ArchitectureDecision:
    return ArchitectureDecision(
        id=uuid.uuid4(),
        architecture_id=arch_id,
        decision_code=code,
        title=f"Decision {code}",
        context="Context",
        decision="Approach",
        rationale="Because",
        alternatives="Nothing",
        consequences="Impact",
        source="AI_GENERATED",
    )


def _plan(
    project_id: uuid.UUID,
    arch_id: uuid.UUID,
    arch_version: int,
    user_id: uuid.UUID,
    version: int = 1,
    status: str = "APPROVED",
) -> ProjectPlan:
    return ProjectPlan(
        id=uuid.uuid4(),
        project_id=project_id,
        version=version,
        title=f"Plan v{version}",
        description="Plan description",
        status=status,
        source="AI_GENERATED",
        source_architecture_id=arch_id,
        source_architecture_version=arch_version,
        created_by=user_id,
    )


def _milestone(
    plan_id: uuid.UUID, code: str, order_index: int = 1
) -> ProjectMilestone:
    return ProjectMilestone(
        id=uuid.uuid4(),
        plan_id=plan_id,
        milestone_code=code,
        name=f"Milestone {code}",
        description="Milestone description",
        order_index=order_index,
        target_description="Target",
        source="AI_GENERATED",
    )


def _epic(
    plan_id: uuid.UUID,
    milestone_id: uuid.UUID,
    code: str,
    order_index: int = 1,
) -> ProjectEpic:
    return ProjectEpic(
        id=uuid.uuid4(),
        plan_id=plan_id,
        milestone_id=milestone_id,
        epic_code=code,
        name=f"Epic {code}",
        description="Epic description",
        priority="HIGH",
        order_index=order_index,
        source="AI_GENERATED",
    )


def _task(
    plan_id: uuid.UUID,
    epic_id: uuid.UUID,
    code: str,
    order_index: int = 1,
    parent_task_id: Optional[uuid.UUID] = None,
) -> ProjectTask:
    return ProjectTask(
        id=uuid.uuid4(),
        plan_id=plan_id,
        epic_id=epic_id,
        parent_task_id=parent_task_id,
        task_code=code,
        title=f"Task {code}",
        description=f"Task {code} description",
        task_type="BACKEND",
        priority="HIGH",
        status="TODO",
        estimated_effort=4.0,
        effort_unit="HOURS",
        order_index=order_index,
        source="AI_GENERATED",
    )


def _dep(
    plan_id: uuid.UUID,
    pred_id: uuid.UUID,
    succ_id: uuid.UUID,
    dep_type: str = "BLOCKS",
) -> ProjectTaskDependency:
    return ProjectTaskDependency(
        id=uuid.uuid4(),
        plan_id=plan_id,
        predecessor_task_id=pred_id,
        successor_task_id=succ_id,
        dependency_type=dep_type,
        description="Dependency description",
    )


def _template(
    code: str = "generic-backend-app",
    version: str = "1.0",
    status: str = "ACTIVE",
    configuration: Optional[Dict[str, Any]] = None,
) -> ApplicationTemplate:
    return ApplicationTemplate(
        id=uuid.uuid4(),
        code=code,
        name=f"Template {code}",
        version=version,
        description="Template description",
        configuration=configuration or {},
        status=status,
    )


def _profile(
    code: str = "python-web-stack",
    version: str = "1.0",
    status: str = "ACTIVE",
    configuration: Optional[Dict[str, Any]] = None,
) -> TechnologyProfile:
    return TechnologyProfile(
        id=uuid.uuid4(),
        code=code,
        name=f"Profile {code}",
        version=version,
        description="Profile description",
        configuration=configuration or {},
        status=status,
    )


# =====================================================================
# Full project seed
# =====================================================================

@dataclass
class Seed:
    user: User
    org: Organization
    project: Optional[Project] = None
    requirements: List[Requirement] = field(default_factory=list)
    reqs_by_code: Dict[str, Requirement] = field(default_factory=dict)
    architecture: Optional[Architecture] = None
    comps_by_code: Dict[str, ArchitectureComponent] = field(default_factory=dict)
    ents_by_code: Dict[str, ArchitectureDataEntity] = field(default_factory=dict)
    apis_by_code: Dict[str, ArchitectureApi] = field(default_factory=dict)
    decs_by_code: Dict[str, ArchitectureDecision] = field(default_factory=dict)
    plan: Optional[ProjectPlan] = None
    milestones_by_code: Dict[str, ProjectMilestone] = field(default_factory=dict)
    epics_by_code: Dict[str, ProjectEpic] = field(default_factory=dict)
    tasks_by_code: Dict[str, ProjectTask] = field(default_factory=dict)
    template: Optional[ApplicationTemplate] = None
    profile: Optional[TechnologyProfile] = None


async def _seed_full_project(
    session, suffix: str = "", plan_status: str = "APPROVED"
) -> Seed:
    """Seed a complete, approved project: requirements, architecture (with
    components/relationships/entities/apis/decisions), plan hierarchy (with
    requirement + architecture mappings), template and profile."""
    seed = Seed(user=_user(suffix), org=_org(suffix))

    seed.project = _project(seed.org.id, suffix)
    session.add_all([seed.user, seed.org, seed.project])
    await session.flush()

    for code, req_type in [("FR-001", "FUNCTIONAL"),
                           ("FR-002", "FUNCTIONAL"),
                           ("FR-003", "FUNCTIONAL"),
                           ("NFR-001", "NON_FUNCTIONAL")]:
        req = _req(seed.project.id, code, req_type=req_type)
        seed.requirements.append(req)
        seed.reqs_by_code[code] = req
    session.add_all(seed.requirements)
    await session.flush()

    seed.architecture = _arch(seed.project.id, seed.user.id)
    session.add(seed.architecture)
    await session.flush()

    comps = [("CMP-001", "CMP-001"), ("CMP-002", "CMP-002")]
    for _c in comps:
        comp = _comp(seed.architecture.id, _c[0])
        seed.comps_by_code[_c[0]] = comp
    session.add_all(seed.comps_by_code.values())
    await session.flush()

    session.add(
        _rel(
            seed.architecture.id,
            seed.comps_by_code["CMP-001"].id,
            seed.comps_by_code["CMP-002"].id,
        )
    )

    for code in ("ENT-001", "ENT-002"):
        seed.ents_by_code[code] = _entity(seed.architecture.id, code)
    for code in ("API-001", "API-002"):
        seed.apis_by_code[code] = _api(seed.architecture.id, code)
    for code in ("ADR-001", "ADR-002"):
        seed.decs_by_code[code] = _decision(seed.architecture.id, code)
    session.add_all(list(seed.ents_by_code.values()))
    session.add_all(list(seed.apis_by_code.values()))
    session.add_all(list(seed.decs_by_code.values()))
    await session.flush()

    seed.plan = _plan(
        seed.project.id, seed.architecture.id, seed.architecture.version,
        seed.user.id,
        status=plan_status,
    )
    template_code = (
        f"generic-backend-app-{suffix}" if suffix else "generic-backend-app"
    )
    profile_code = (
        f"python-web-stack-{suffix}" if suffix else "python-web-stack"
    )
    seed.template = _template(template_code)
    seed.profile = _profile(profile_code)
    session.add_all([seed.plan, seed.template, seed.profile])
    await session.flush()

    # Build plan hierarchy. Collection associations are set while the owning
    # objects are still transient (before their first flush) so no async
    # lazy-load is triggered by relationship assignment.
    m1 = _milestone(seed.plan.id, "M-001", 1)
    m2 = _milestone(seed.plan.id, "M-002", 2)
    m1.requirements = [
        seed.reqs_by_code["FR-001"], seed.reqs_by_code["FR-002"],
    ]
    m2.requirements = [
        seed.reqs_by_code["FR-003"], seed.reqs_by_code["NFR-001"],
    ]
    seed.milestones_by_code = {"M-001": m1, "M-002": m2}
    session.add_all([m1, m2])
    await session.flush()

    e1 = _epic(seed.plan.id, m1.id, "EPIC-001", 1)
    e2 = _epic(seed.plan.id, m1.id, "EPIC-002", 2)
    e3 = _epic(seed.plan.id, m2.id, "EPIC-003", 1)
    e1.requirements = [seed.reqs_by_code["FR-001"]]
    e2.requirements = [
        seed.reqs_by_code["FR-002"], seed.reqs_by_code["FR-003"],
    ]
    e3.requirements = [seed.reqs_by_code["NFR-001"]]
    seed.epics_by_code = {"EPIC-001": e1, "EPIC-002": e2, "EPIC-003": e3}
    session.add_all([e1, e2, e3])
    await session.flush()

    t1 = _task(seed.plan.id, e1.id, "TASK-001", 1)
    t2 = _task(seed.plan.id, e1.id, "TASK-002", 2)
    t3 = _task(seed.plan.id, e2.id, "TASK-003", 1)
    t4 = _task(seed.plan.id, e3.id, "TASK-004", 1, parent_task_id=t1.id)
    t1.requirements = [seed.reqs_by_code["FR-001"]]
    t2.requirements = [
        seed.reqs_by_code["FR-001"], seed.reqs_by_code["FR-002"],
    ]
    t3.requirements = [seed.reqs_by_code["FR-003"]]
    t4.requirements = [seed.reqs_by_code["NFR-001"]]
    t1.components = [seed.comps_by_code["CMP-001"]]
    t2.components = [seed.comps_by_code["CMP-002"]]
    t3.components = [
        seed.comps_by_code["CMP-001"], seed.comps_by_code["CMP-002"],
    ]
    t1.apis = [seed.apis_by_code["API-001"]]
    t3.apis = [seed.apis_by_code["API-002"]]
    t3.data_entities = [
        seed.ents_by_code["ENT-001"], seed.ents_by_code["ENT-002"],
    ]
    seed.tasks_by_code = {
        "TASK-001": t1, "TASK-002": t2, "TASK-003": t3, "TASK-004": t4,
    }
    session.add_all([t1, t2, t3, t4])
    await session.flush()

    session.add_all([
        _dep(seed.plan.id, t1.id, t2.id, "BLOCKS"),
        _dep(seed.plan.id, t2.id, t3.id, "DEPENDS_ON"),
        _dep(seed.plan.id, t3.id, t4.id, "RELATED_TO"),
    ])

    await session.commit()
    return seed


def _request(
    seed: Seed,
    workspace_root: str = "C:/tmp/disasterforge-workspace",
    user_request: str = "Build the flood-response dispatch application.",
    **overrides: Any,
) -> GenerationRequest:
    base = dict(
        project_id=seed.project.id,
        source_plan_id=seed.plan.id,
        template_id=seed.template.id,
        technology_profile_id=seed.profile.id,
        workspace_root=workspace_root,
        user_request=user_request,
    )
    base.update(overrides)
    return GenerationRequest(**base)


# =====================================================================
# A. Happy path
# =====================================================================

class TestHappyPathAssembly:
    @pytest.mark.asyncio
    async def test_full_context_assembled_from_project_sources(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            request = _request(seed)
            context = await generation_context_service.assemble(session, request)

            # Project
            assert isinstance(context.project, ProjectContextSnapshot)
            assert context.project.project_id == str(seed.project.id)
            assert context.project.project_name == seed.project.name
            assert context.project.disaster_type == "flood"

            # Requirements (sorted by requirement_code)
            assert [r.requirement_code for r in context.requirements] == [
                "FR-001", "FR-002", "FR-003", "NFR-001",
            ]

            # Architecture
            assert isinstance(context.architecture, ArchitectureSnapshot)
            assert context.architecture.architecture_id == str(seed.architecture.id)
            assert context.architecture.version == seed.architecture.version
            assert context.architecture.architecture_style == "MODULAR_MONOLITH"
            assert [c.component_code for c in context.architecture.components] == [
                "CMP-001", "CMP-002",
            ]
            assert [
                (
                    r.source_component_code,
                    r.target_component_code,
                    r.relationship_type,
                )
                for r in context.architecture.component_relationships
            ] == [("CMP-001", "CMP-002", "CALLS")]
            assert [e.entity_code for e in context.architecture.data_entities] == [
                "ENT-001", "ENT-002",
            ]
            assert [a.api_code for a in context.architecture.apis] == [
                "API-001", "API-002",
            ]
            assert [
                d.decision_code for d in context.architecture.architecture_decisions
            ] == ["ADR-001", "ADR-002"]

            # Plan
            assert isinstance(context.project_plan, ProjectPlanSnapshot)
            assert context.project_plan.plan_id == str(seed.plan.id)
            assert context.project_plan.plan_version == "1"
            assert [m.code for m in context.project_plan.milestones] == [
                "M-001", "M-002",
            ]
            assert [e.code for e in context.project_plan.epics] == [
                "EPIC-001", "EPIC-003", "EPIC-002",
            ]
            assert [
                e.milestone_code for e in context.project_plan.epics
            ] == ["M-001", "M-002", "M-001"]
            assert [t.code for t in context.project_plan.tasks] == [
                "TASK-001", "TASK-003", "TASK-004", "TASK-002",
            ]
            tasks_by_code = {t.code: t for t in context.project_plan.tasks}
            assert tasks_by_code["TASK-001"].epic_code == "EPIC-001"
            assert tasks_by_code["TASK-002"].epic_code == "EPIC-001"
            assert tasks_by_code["TASK-004"].epic_code == "EPIC-003"
            assert tasks_by_code["TASK-004"].parent_task_code == "TASK-001"
            assert tasks_by_code["TASK-001"].parent_task_code is None
            assert [
                (
                    d.predecessor_task_code,
                    d.successor_task_code,
                    d.dependency_type,
                )
                for d in context.project_plan.dependencies
            ] == [
                ("TASK-001", "TASK-002", "BLOCKS"),
                ("TASK-002", "TASK-003", "DEPENDS_ON"),
                ("TASK-003", "TASK-004", "RELATED_TO"),
            ]

            # Requirement mappings
            req_map = {
                rm.requirement_code: rm for rm in context.project_plan.requirement_mappings
            }
            assert set(req_map) == {"FR-001", "FR-002", "FR-003", "NFR-001"}
            assert req_map["FR-001"].milestone_codes == ["M-001"]
            assert req_map["FR-001"].epic_codes == ["EPIC-001"]
            assert req_map["FR-001"].task_codes == ["TASK-001", "TASK-002"]
            assert req_map["FR-002"].task_codes == ["TASK-002"]
            assert req_map["FR-003"].milestone_codes == ["M-002"]
            assert req_map["NFR-001"].epic_codes == ["EPIC-003"]
            assert req_map["NFR-001"].task_codes == ["TASK-004"]

            # Architecture mappings
            arch_map = {
                am.task_code: am for am in context.project_plan.architecture_mappings
            }
            assert set(arch_map) == {"TASK-001", "TASK-002", "TASK-003"}
            assert arch_map["TASK-001"].component_codes == ["CMP-001"]
            assert arch_map["TASK-001"].api_codes == ["API-001"]
            assert arch_map["TASK-002"].component_codes == ["CMP-002"]
            assert arch_map["TASK-003"].component_codes == ["CMP-001", "CMP-002"]
            assert arch_map["TASK-003"].data_entity_codes == ["ENT-001", "ENT-002"]
            assert arch_map["TASK-003"].api_codes == ["API-002"]

            # Template / profile / request
            assert isinstance(context.template, TemplateSnapshot)
            assert context.template.template_code == seed.template.code
            assert isinstance(context.technology_profile, TechnologyProfileSnapshot)
            assert (
                context.technology_profile.technology_profile_code
                == seed.profile.code
            )
            assert context.user_request == request.user_request


# =====================================================================
# B. Agent-input compatibility
# =====================================================================

class TestAgentInputCompatibility:
    @pytest.mark.asyncio
    async def test_to_agent_input_returns_valid_specification_input(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            request = _request(seed)
            context = await generation_context_service.assemble(session, request)

            agent_input = context.to_agent_input()
            assert isinstance(agent_input, GenerationSpecificationInput)

            # Re-validate from serialized form.
            rebuilt = GenerationSpecificationInput.model_validate(
                agent_input.model_dump(mode="json")
            )
            assert rebuilt == agent_input

            assert agent_input.project.project_id == str(seed.project.id)
            assert [r.requirement_code for r in agent_input.requirements] == [
                "FR-001", "FR-002", "FR-003", "NFR-001",
            ]
            assert agent_input.project_plan.plan_id == str(seed.plan.id)
            assert agent_input.template.template_code == seed.template.code
            assert (
                agent_input.technology_profile.technology_profile_code
                == seed.profile.code
            )
            assert agent_input.user_request == request.user_request

    @pytest.mark.asyncio
    async def test_agent_input_schema_matches_canonical_fixture(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            request = _request(seed)
            context = await generation_context_service.assemble(session, request)

            agent_input = context.to_agent_input()
            assert set(agent_input.model_dump().keys()) == set(
                SPECIFICATION_INPUT.model_dump().keys()
            )
            assert agent_input.__class__ is GenerationSpecificationInput


# =====================================================================
# C. Determinism
# =====================================================================

class TestDeterministicAssembly:
    @pytest.mark.asyncio
    async def test_same_db_state_produces_identical_context(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            request = _request(seed)

            context_a = await generation_context_service.assemble(session, request)
            dump_a = context_a.model_dump(mode="json")

        async with async_session_maker() as session:
            context_b = await generation_context_service.assemble(session, request)
            dump_b = context_b.model_dump(mode="json")

        assert dump_a == dump_b
        assert json.dumps(dump_a, sort_keys=True) == json.dumps(
            dump_b, sort_keys=True
        )


# =====================================================================
# D. Requirement approval filtering
# =====================================================================

class TestRequirementApprovalFiltering:
    @pytest.mark.asyncio
    async def test_only_approved_requirements_surface(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            # Downgrade some requirements after seeding.
            seed.reqs_by_code["FR-002"].status = "DRAFT"
            seed.reqs_by_code["NFR-001"].status = "REJECTED"
            session.add(seed.reqs_by_code["FR-002"])
            session.add(seed.reqs_by_code["NFR-001"])
            await session.commit()

            context = await generation_context_service.assemble(
                session, _request(seed)
            )
            assert [r.requirement_code for r in context.requirements] == [
                "FR-001", "FR-003",
            ]

    @pytest.mark.asyncio
    async def test_no_approved_requirements_raises(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            for req in seed.requirements:
                req.status = "DRAFT"
            await session.commit()

            with pytest.raises(GenerationRequirementsUnavailableError):
                await generation_context_service.assemble(session, _request(seed))


# =====================================================================
# E. Architecture approval gating
# =====================================================================

class TestArchitectureApprovalGating:
    @pytest.mark.asyncio
    async def test_unapproved_pinned_architecture_rejected(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            seed.architecture.status = "DRAFT"
            await session.commit()

            with pytest.raises(GenerationArchitectureUnavailableError):
                await generation_context_service.assemble(session, _request(seed))

    @pytest.mark.asyncio
    async def test_version_mismatch_rejected(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            seed.plan.source_architecture_version = 99
            await session.commit()

            with pytest.raises(GenerationArchitectureUnavailableError):
                await generation_context_service.assemble(session, _request(seed))

    @pytest.mark.asyncio
    async def test_pinned_architecture_used_not_latest(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            # A newer approved architecture exists, but the plan pins the
            # original one. No "latest approved" selection may occur.
            newer = _arch(
                seed.project.id, seed.user.id, version=seed.architecture.version + 1
            )
            session.add(newer)
            await session.commit()

            context = await generation_context_service.assemble(
                session, _request(seed)
            )
            assert context.architecture.architecture_id == str(
                seed.architecture.id
            )
            assert context.architecture.version == seed.architecture.version


# =====================================================================
# F. Plan approval gating
# =====================================================================

class TestPlanApprovalGating:
    @pytest.mark.parametrize("status", ["DRAFT", "IN_REVIEW", "REJECTED"])
    @pytest.mark.asyncio
    async def test_non_approved_plan_rejected(self, status):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session, plan_status=status)
            with pytest.raises(GenerationSourcePlanNotApprovedError):
                await generation_context_service.assemble(session, _request(seed))


# =====================================================================
# G. Cross-project isolation
# =====================================================================

class TestProjectIsolation:
    @pytest.mark.asyncio
    async def test_foreign_plan_id_rejected(self):
        async with async_session_maker() as session:
            seed_a = await _seed_full_project(session, suffix="A")
            seed_b = await _seed_full_project(session, suffix="B")

            request = _request(seed_a, source_plan_id=seed_b.plan.id)
            with pytest.raises(GenerationSourcePlanNotFoundError):
                await generation_context_service.assemble(session, request)

    @pytest.mark.asyncio
    async def test_foreign_sources_never_leak_into_context(self):
        async with async_session_maker() as session:
            seed_a = await _seed_full_project(session, suffix="A")
            seed_b = await _seed_full_project(session, suffix="B")

            # Add project-B-only approved data that must never surface.
            extra_req = _req(seed_b.project.id, "FR-099")
            extra_comp = _comp(seed_b.architecture.id, "CMP-999")
            session.add_all([extra_req, extra_comp])
            await session.commit()

            context = await generation_context_service.assemble(
                session, _request(seed_a)
            )
            assert "FR-099" not in [
                r.requirement_code for r in context.requirements
            ]
            assert "CMP-999" not in [
                c.component_code for c in context.architecture.components
            ]
            assert context.project.project_id == str(seed_a.project.id)
            assert context.architecture.architecture_id == str(
                seed_a.architecture.id
            )

    @pytest.mark.asyncio
    async def test_foreign_requirements_never_bleed_via_mappings(self):
        async with async_session_maker() as session:
            seed_a = await _seed_full_project(session, suffix="A")
            seed_b = await _seed_full_project(session, suffix="B")
            extra_req = _req(seed_b.project.id, "FR-099")
            session.add(extra_req)
            await session.commit()

            context_a = await generation_context_service.assemble(
                session, _request(seed_a)
            )
            mapped_codes = {
                rm.requirement_code
                for rm in context_a.project_plan.requirement_mappings
            }
            assert "FR-099" not in mapped_codes


# =====================================================================
# H. Template / profile availability
# =====================================================================

class TestTemplateProfileAvailability:
    @pytest.mark.asyncio
    async def test_inactive_template_rejected(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            seed.template.status = "INACTIVE"
            await session.commit()

            with pytest.raises(GenerationTemplateUnavailableError):
                await generation_context_service.assemble(session, _request(seed))

    @pytest.mark.asyncio
    async def test_inactive_profile_rejected(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            seed.profile.status = "INACTIVE"
            await session.commit()

            with pytest.raises(GenerationTechnologyProfileUnavailableError):
                await generation_context_service.assemble(session, _request(seed))


# =====================================================================
# I. Missing-source errors
# =====================================================================

class TestMissingSourceErrors:
    @pytest.mark.asyncio
    async def test_missing_project(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            request = _request(seed, project_id=uuid.uuid4())
            with pytest.raises(GenerationProjectNotFoundError):
                await generation_context_service.assemble(session, request)

    @pytest.mark.asyncio
    async def test_missing_source_plan(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            request = _request(seed, source_plan_id=uuid.uuid4())
            with pytest.raises(GenerationSourcePlanNotFoundError):
                await generation_context_service.assemble(session, request)

    @pytest.mark.asyncio
    async def test_missing_template(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            request = _request(seed, template_id=uuid.uuid4())
            with pytest.raises(GenerationTemplateUnavailableError):
                await generation_context_service.assemble(session, request)

    @pytest.mark.asyncio
    async def test_missing_profile(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            request = _request(seed, technology_profile_id=uuid.uuid4())
            with pytest.raises(GenerationTechnologyProfileUnavailableError):
                await generation_context_service.assemble(session, request)

    @pytest.mark.asyncio
    async def test_all_context_errors_are_value_errors(self):
        assert issubclass(GenerationContextError, ValueError)
        for err_cls in (
            GenerationProjectNotFoundError,
            GenerationSourcePlanNotFoundError,
            GenerationSourcePlanNotApprovedError,
            GenerationArchitectureUnavailableError,
            GenerationRequirementsUnavailableError,
            GenerationTemplateUnavailableError,
            GenerationTechnologyProfileUnavailableError,
            GenerationContextAssemblyError,
        ):
            assert issubclass(err_cls, GenerationContextError)


# =====================================================================
# Data-integrity errors
# =====================================================================

class TestDataIntegrityErrors:
    @pytest.mark.asyncio
    async def test_epic_without_milestone_rejected(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            orphan_epic = ProjectEpic(
                id=uuid.uuid4(),
                plan_id=seed.plan.id,
                milestone_id=None,
                epic_code="EPIC-ORPHAN",
                name="Orphan",
                description="Orphan epic",
                priority="HIGH",
                order_index=99,
                source="AI_GENERATED",
            )
            session.add(orphan_epic)
            await session.commit()

            with pytest.raises(GenerationContextAssemblyError):
                await generation_context_service.assemble(session, _request(seed))

    @pytest.mark.asyncio
    async def test_task_without_epic_rejected(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            orphan_task = ProjectTask(
                id=uuid.uuid4(),
                plan_id=seed.plan.id,
                epic_id=None,
                task_code="TASK-ORPHAN",
                title="Orphan task",
                description="Orphan task description",
                task_type="BACKEND",
                priority="HIGH",
                status="TODO",
                estimated_effort=1.0,
                effort_unit="HOURS",
                order_index=99,
                source="AI_GENERATED",
            )
            session.add(orphan_task)
            await session.commit()

            with pytest.raises(GenerationContextAssemblyError):
                await generation_context_service.assemble(session, _request(seed))


# =====================================================================
# J. Read-only behavior
# =====================================================================

class TestReadOnlyAssembly:
    @pytest.mark.asyncio
    async def test_assembly_does_not_mutate_or_create_records(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            request = _request(seed)

            await generation_context_service.assemble(session, request)

            # Nothing staged for commit on the session.
            assert not session.dirty
            assert not session.new

            # No application-generation artifacts created.
            for model in (
                ApplicationGeneration,
                Application,
                ApplicationModule,
                ApplicationArtifact,
            ):
                count = (
                    await session.execute(
                        select(func.count()).select_from(model)
                    )
                ).scalar_one()
                assert count == 0

            # Source records unchanged (authoritative state preserved).
            plan = await session.get(ProjectPlan, seed.plan.id)
            arch = await session.get(Architecture, seed.architecture.id)
            template = await session.get(ApplicationTemplate, seed.template.id)
            profile = await session.get(TechnologyProfile, seed.profile.id)
            assert plan.status == "APPROVED"
            assert arch.status == "APPROVED"
            assert template.status == "ACTIVE"
            assert profile.status == "ACTIVE"
            req = await session.get(Requirement, seed.reqs_by_code["FR-001"].id)
            assert req.status == "APPROVED"


# =====================================================================
# K. No LLM / agent invocation
# =====================================================================

class TestNoLLMInvocation:
    @pytest.mark.asyncio
    async def test_generation_agent_execute_never_called(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            request = _request(seed)

            with patch.object(
                GenerationSpecificationAgent,
                "execute",
                new=AsyncMock(side_effect=AssertionError("agent executed")),
            ) as agent_execute:
                context = await generation_context_service.assemble(
                    session, request
                )
            agent_execute.assert_not_awaited()
            assert context.project.project_id == str(seed.project.id)

    @pytest.mark.asyncio
    async def test_orchestrator_agent_boundary_not_reached(self):
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            with patch(
                "app.services.generation_orchestrator.ApplicationGenerationOrchestrator.orchestrate",
                new=AsyncMock(side_effect=AssertionError("pipeline invoked")),
            ) as orchestrate_mock:
                await generation_context_service.assemble(session, _request(seed))
            orchestrate_mock.assert_not_awaited()


# =====================================================================
# L. No filesystem / scaffolding usage
# =====================================================================

class TestNoFilesystemUsage:
    @pytest.mark.asyncio
    async def test_assembly_writes_nothing_to_disk(self, tmp_path):
        workspace = tmp_path / "generation-workspace"
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            request = _request(seed, workspace_root=str(workspace))
            await generation_context_service.assemble(session, request)

        assert list(tmp_path.iterdir()) == []
        assert not workspace.exists()

    def test_source_inspection_no_infra_imports(self):
        """The module must not import OS/filesystem/network/provider/scaffolding
        infrastructure. AST-level import scan is precise for this purpose."""
        source = inspect.getsource(gen_context_module)
        tree = ast.parse(source)

        imported_paths: set = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_paths.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported_paths.add(node.module)

        forbidden_prefixes = {
            "os",
            "sys",
            "pathlib",
            "shutil",
            "subprocess",
            "tempfile",
            "httpx",
            "requests",
            "aiohttp",
            "alembic",
            "app.db",
            "app.main",
            "app.services.scaffolding",
            "app.services.application",
            "app.services.scaffolding_lifecycle",
            "app.services.scaffolding_evaluation",
            "app.services.application_generation",
            "ai_engine.providers",
        }
        violations = {
            path for path in imported_paths
            if any(path == prefix or path.startswith(prefix + ".") for prefix in forbidden_prefixes)
        }
        assert not violations, f"forbidden imports in generation_context: {violations}"

    def test_source_inspection_no_infra_api_calls(self):
        source = inspect.getsource(gen_context_module)
        tree = ast.parse(source)

        called_attrs: set = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                called_attrs.add(node.func.attr)

        forbidden_calls = {
            "commit",
            "flush",
            "execute",
            "render",
            "open",
            "mkdir",
            "write_text",
            "write_bytes",
        }
        assert called_attrs.isdisjoint(forbidden_calls)

    def test_source_inspection_no_llm_provider_identifiers(self):
        source = inspect.getsource(gen_context_module)
        for token in (
            "MockProvider",
            "GeminiProvider",
            "LLMProvider",
            "get_llm_provider",
            "generate_structured",
            "GenerationSpecificationAgent",
            "SafeFileWriter",
            "ScaffoldingEngine",
        ):
            assert token not in source, f"LLM/scaffolding token present: {token}"


# =====================================================================
# M. Secret safety / serialization
# =====================================================================

class TestSecretSafety:
    def _assert_no_secret_hints(self, blob: str) -> None:
        lower = blob.lower()
        for hint in (
            "api_key",
            "apikey",
            "password",
            "passwd",
            "secret",
            "token",
            "credential",
            "private_key",
            "authorization",
        ):
            assert hint not in lower, f"secret hint leaked in context JSON: {hint}"

    @pytest.mark.asyncio
    async def test_serialized_context_json_safe(self):
        template_config = {
            "structure": {"layout": "MODULAR", "sections": ["core"]},
            "description": "inert structure metadata",
        }
        profile_config = {
            "backend": {"language": "python", "framework": "fastapi"},
            "database": {"engine": "postgresql"},
        }
        async with async_session_maker() as session:
            seed = await _seed_full_project(session)
            seed.template.configuration = template_config
            seed.profile.configuration = profile_config
            await session.commit()

            context = await generation_context_service.assemble(
                session, _request(seed)
            )

            # Configurations are preserved verbatim and are secret-free.
            assert context.template.configuration == template_config
            assert context.technology_profile.configuration == profile_config

            payload = context.model_dump(mode="json")
            blob = json.dumps(payload)
            assert json.loads(blob) == payload
            self._assert_no_secret_hints(blob)


# =====================================================================
# Alembic integrity
# =====================================================================

class TestAlembicHeadIntegrity:
    def test_no_new_alembic_head(self):
        """The alembic graph must have exactly one head: 7a3e5b91c2d4."""
        import re as _re
        versions_dir = (
            Path(__file__).resolve().parent.parent / "alembic" / "versions"
        )
        revisions: Dict[str, Optional[str]] = {}
        for path in versions_dir.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            rev_m = _re.search(
                r"revision[^\n]*=\s*['\"]([^'\"]+)['\"]", text
            )
            if not rev_m:
                continue
            rev = rev_m.group(1)
            down_m = _re.search(
                r"down_revision[^\n]*=\s*(?:['\"]([^'\"]+)['\"]|None)",
                text,
            )
            down = down_m.group(1) if (down_m and down_m.group(1)) else None
            revisions[rev] = down

        parents = {down for down in revisions.values() if down}
        assert parents.issubset(revisions), (
            "alembic graph references an unknown parent revision"
        )
        heads = set(revisions) - parents
        assert len(heads) == 1
        assert heads == {"7a3e5b91c2d4"}