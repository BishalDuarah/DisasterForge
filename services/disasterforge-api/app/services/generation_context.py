"""
Sprint 5.6B — Authoritative Generation Context Assembly.

WHY THIS SERVICE EXISTS
-----------------------
Sprint 5.6A defined the orchestration contracts (``GenerationRequest`` and
``GenerationContext``). This phase implements the first real pipeline stage:
CONTEXT. ``GenerationContextService.assemble()`` loads the authoritative,
approved source records from the database for a ``GenerationRequest`` and
assembles the existing ``GenerationContext`` using the ai-engine snapshot
schemas. The assembled context is deterministic and DB-free, and is directly
adaptable to ``GenerationSpecificationInput`` through
``GenerationContext.to_agent_input()``.

AUTHORITY AND SCOPE
-------------------
The context is assembled ONLY from approved sources:
  * the project (the owning resource of everything below),
  * the user-selected source plan — must exist IN this project and be APPROVED,
  * the architecture the source plan PINNED (``source_architecture_id`` /
    ``source_architecture_version``) — must exist IN this project and be
    APPROVED. The pinned architecture is the authority; no arbitrary
    "latest approved" selection is ever made,
  * the approved requirements OF THIS PROJECT (at least one),
  * the selected application template — must exist and be ACTIVE,
  * the selected technology profile — must exist and be ACTIVE.

WHAT THIS SERVICE DOES NOT DO
-----------------------------
  * no LLM provider calls and no agent execution,
  * no filesystem, scaffolding, template rendering, or manifest generation,
  * no persistence writes of any kind (context assembly is read-only),
  * no database migration,
  * no events, tasks, queues, or workflow instruments,
  * no duplicate source-category contracts (the ai-engine snapshot schemas are
    reused as-is).

DETERMINISM
-----------
Every collection is explicitly sorted before snapshot construction so the same
authoritative database state always yields the same context. No timestamps,
random UUIDs, or counters are introduced.

DISASTER-AGNOSTIC
-----------------
Nothing in this service reasons about flood, earthquake, or any other
disaster type. Snapshots only carry approved, structured source data.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy.ext.asyncio import AsyncSession

from ai_engine.agents.generation import (
    ArchitectureApiSnapshot,
    ArchitectureComponentSnapshot,
    ArchitectureDataEntitySnapshot,
    ArchitectureDecisionSnapshot,
    ArchitectureRelationshipSnapshot,
    ArchitectureSnapshot,
    PlanArchitectureMappingSnapshot,
    PlanDependencySnapshot,
    PlanEpicSnapshot,
    PlanMilestoneSnapshot,
    PlanRequirementMappingSnapshot,
    PlanTaskSnapshot,
    ProjectContextSnapshot,
    ProjectPlanSnapshot,
    RequirementSnapshot,
    TechnologyProfileSnapshot,
    TemplateSnapshot,
)
from app.models.architecture import (
    Architecture,
    ArchitectureApi,
    ArchitectureComponent,
    ArchitectureDataEntity,
    ArchitectureDecision,
    ComponentRelationship,
)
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
from app.repositories.architecture import ArchitectureRepository
from app.repositories.plan import PlanRepository
from app.repositories.project import ProjectRepository
from app.repositories.requirement import RequirementRepository
from app.repositories.template import (
    ApplicationTemplateRepository,
    TechnologyProfileRepository,
)
from app.services.generation_orchestrator import (
    GenerationContext,
    GenerationRequest,
)


# =====================================================================
# Errors
# =====================================================================

class GenerationContextError(ValueError):
    """Base error for authoritative generation-context assembly (5.6B)."""


class GenerationProjectNotFoundError(GenerationContextError):
    """The owning project could not be found."""


class GenerationSourcePlanNotFoundError(GenerationContextError):
    """The requested source plan does not exist in the project."""


class GenerationSourcePlanNotApprovedError(GenerationContextError):
    """The requested source plan is not APPROVED."""


class GenerationArchitectureUnavailableError(GenerationContextError):
    """The architecture pinned by the source plan is not an approved record
    in this project."""


class GenerationRequirementsUnavailableError(GenerationContextError):
    """The project has no approved requirements to assemble a context from."""


class GenerationTemplateUnavailableError(GenerationContextError):
    """The requested application template does not exist or is not ACTIVE."""


class GenerationTechnologyProfileUnavailableError(GenerationContextError):
    """The requested technology profile does not exist or is not ACTIVE."""


class GenerationContextAssemblyError(GenerationContextError):
    """The approved plan hierarchy is internally inconsistent (e.g. an epic
    without an owning milestone, a task without an owning epic, or a
    dependency referencing an unknown task)."""


# =====================================================================
# Repositories (module-level singletons, consistent with service layer)
# =====================================================================

project_repository = ProjectRepository()
plan_repository = PlanRepository()
architecture_repository = ArchitectureRepository()
requirement_repository = RequirementRepository()
application_template_repository = ApplicationTemplateRepository()
technology_profile_repository = TechnologyProfileRepository()


# =====================================================================
# GenerationContextService
# =====================================================================

class GenerationContextService:
    """Loads authoritative approved sources from the DB and assembles a
    deterministic ``GenerationContext`` for a ``GenerationRequest``.

    The service is intentionally DB-bound and read-only: it performs SELECTs
    through the existing repositories and constructs snapshot objects. It
    never commits, never invokes the generation-specification agent, and
    never touches the filesystem or any LLM provider.
    """

    def __init__(
        self,
        *,
        project_repo: Optional[ProjectRepository] = None,
        plan_repo: Optional[PlanRepository] = None,
        architecture_repo: Optional[ArchitectureRepository] = None,
        requirement_repo: Optional[RequirementRepository] = None,
        template_repo: Optional[ApplicationTemplateRepository] = None,
        profile_repo: Optional[TechnologyProfileRepository] = None,
    ) -> None:
        self.project_repo = project_repo or project_repository
        self.plan_repo = plan_repo or plan_repository
        self.architecture_repo = architecture_repo or architecture_repository
        self.requirement_repo = requirement_repo or requirement_repository
        self.template_repo = template_repo or application_template_repository
        self.profile_repo = profile_repo or technology_profile_repository

    # -----------------------------------------------------------------
    # Public boundary
    # -----------------------------------------------------------------

    async def assemble(
        self,
        db: AsyncSession,
        request: GenerationRequest,
    ) -> GenerationContext:
        """Assemble the authoritative, deterministic generation context.

        Source loading follows a fixed, deterministic order:
        project -> source plan -> pinned architecture -> approved
        requirements -> active template -> active profile.
        """
        project = await self._load_project(db, request.project_id)
        plan = await self._load_source_plan(
            db, request.project_id, request.source_plan_id
        )
        architecture = await self._load_source_architecture(
            db, request.project_id, plan
        )
        requirements = await self._load_approved_requirements(
            db, request.project_id
        )
        template = await self._load_active_template(db, request.template_id)
        profile = await self._load_active_profile(
            db, request.technology_profile_id
        )

        return GenerationContext(
            project=self._project_snapshot(project),
            requirements=[
                self._requirement_snapshot(requirement)
                for requirement in requirements
            ],
            architecture=self._architecture_snapshot(architecture),
            project_plan=self._plan_snapshot(plan),
            template=self._template_snapshot(template),
            technology_profile=self._profile_snapshot(profile),
            user_request=request.user_request,
        )

    # -----------------------------------------------------------------
    # Source loading (authoritative, project-scoped, approval-gated)
    # -----------------------------------------------------------------

    async def _load_project(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
    ) -> Project:
        project = await self.project_repo.get_by_id(db, project_id)
        if project is None:
            raise GenerationProjectNotFoundError(
                "Generation context requires an existing project; "
                "the project was not found."
            )
        return project

    async def _load_source_plan(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        source_plan_id: uuid.UUID,
    ) -> ProjectPlan:
        plan = await self.plan_repo.get_plan_by_id(
            db, project_id, source_plan_id
        )
        if plan is None:
            raise GenerationSourcePlanNotFoundError(
                "Generation context requires an approved source project plan "
                "in this project; the source plan was not found."
            )
        if plan.status != "APPROVED":
            raise GenerationSourcePlanNotApprovedError(
                "Generation context requires an approved source project plan; "
                f"the source plan is in status {plan.status!r}."
            )
        return plan

    async def _load_source_architecture(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        plan: ProjectPlan,
    ) -> Architecture:
        architecture = await self.architecture_repo.get_by_id(
            db, project_id, plan.source_architecture_id
        )
        if architecture is None:
            raise GenerationArchitectureUnavailableError(
                "The source architecture recorded on the project plan is not "
                "available in this project."
            )
        if architecture.version != plan.source_architecture_version:
            raise GenerationArchitectureUnavailableError(
                "The source architecture pinned by the project plan no longer "
                "matches the resolved architecture version."
            )
        if architecture.status != "APPROVED":
            raise GenerationArchitectureUnavailableError(
                "The source architecture pinned by the project plan is not "
                f"approved (status {architecture.status!r})."
            )
        return architecture

    async def _load_approved_requirements(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
    ) -> List[Requirement]:
        requirements = await self.requirement_repo.list_for_project(
            db, project_id=project_id, status_filter="APPROVED"
        )
        requirements = sorted(
            requirements,
            key=lambda r: (r.requirement_code, str(r.id)),
        )
        if not requirements:
            raise GenerationRequirementsUnavailableError(
                "Generation context requires at least one approved requirement "
                "in this project; no approved requirements were found."
            )
        return requirements

    async def _load_active_template(
        self,
        db: AsyncSession,
        template_id: uuid.UUID,
    ) -> ApplicationTemplate:
        template = await self.template_repo.get_by_id(db, template_id)
        if template is None:
            raise GenerationTemplateUnavailableError(
                "Generation context requires an active application template; "
                "the template was not found."
            )
        if template.status != "ACTIVE":
            raise GenerationTemplateUnavailableError(
                "Generation context requires an active application template; "
                f"the template is in status {template.status!r}."
            )
        return template

    async def _load_active_profile(
        self,
        db: AsyncSession,
        profile_id: uuid.UUID,
    ) -> TechnologyProfile:
        profile = await self.profile_repo.get_by_id(db, profile_id)
        if profile is None:
            raise GenerationTechnologyProfileUnavailableError(
                "Generation context requires an active technology profile; "
                "the profile was not found."
            )
        if profile.status != "ACTIVE":
            raise GenerationTechnologyProfileUnavailableError(
                "Generation context requires an active technology profile; "
                f"the profile is in status {profile.status!r}."
            )
        return profile

    # -----------------------------------------------------------------
    # Snapshot construction (deterministic, DB-free)
    # -----------------------------------------------------------------

    @staticmethod
    def _project_snapshot(project: Project) -> ProjectContextSnapshot:
        return ProjectContextSnapshot(
            project_id=str(project.id),
            project_name=project.name,
            project_description=project.description or "",
            disaster_type=project.disaster_type or "",
        )

    @staticmethod
    def _requirement_snapshot(
        requirement: Requirement,
    ) -> RequirementSnapshot:
        return RequirementSnapshot(
            id=str(requirement.id),
            requirement_code=requirement.requirement_code,
            title=requirement.title,
            description=requirement.description,
            requirement_type=requirement.requirement_type,
            priority=requirement.priority,
        )

    @staticmethod
    def _template_snapshot(
        template: ApplicationTemplate,
    ) -> TemplateSnapshot:
        return TemplateSnapshot(
            template_code=template.code,
            template_version=template.version,
            name=template.name,
            description=template.description or "",
            configuration=template.configuration,
        )

    @staticmethod
    def _profile_snapshot(
        profile: TechnologyProfile,
    ) -> TechnologyProfileSnapshot:
        return TechnologyProfileSnapshot(
            technology_profile_code=profile.code,
            technology_profile_version=profile.version,
            name=profile.name,
            description=profile.description or "",
            configuration=profile.configuration,
        )

    def _architecture_snapshot(
        self,
        architecture: Architecture,
    ) -> ArchitectureSnapshot:
        component_by_id: Dict[uuid.UUID, ArchitectureComponent] = {
            component.id: component
            for component in architecture.components
        }

        components = [
            self._component_snapshot(component)
            for component in sorted(
                architecture.components,
                key=lambda c: (c.component_code, str(c.id)),
            )
        ]
        relationships = [
            self._relationship_snapshot(relationship, component_by_id)
            for relationship in architecture.component_relationships
        ]
        relationships.sort(
            key=lambda snapshot: (
                snapshot.source_component_code,
                snapshot.target_component_code,
                snapshot.relationship_type,
            )
        )
        data_entities = [
            self._data_entity_snapshot(entity)
            for entity in sorted(
                architecture.data_entities,
                key=lambda e: (e.entity_code, str(e.id)),
            )
        ]
        apis = [
            self._api_snapshot(api)
            for api in sorted(
                architecture.apis,
                key=lambda a: (a.api_code, str(a.id)),
            )
        ]
        decisions = [
            self._decision_snapshot(decision)
            for decision in sorted(
                architecture.decisions,
                key=lambda d: (d.decision_code, str(d.id)),
            )
        ]

        return ArchitectureSnapshot(
            architecture_id=str(architecture.id),
            version=architecture.version,
            architecture_style=architecture.architecture_style,
            title=architecture.title,
            description=architecture.description,
            components=components,
            component_relationships=relationships,
            data_entities=data_entities,
            apis=apis,
            architecture_decisions=decisions,
        )

    @staticmethod
    def _component_snapshot(
        component: ArchitectureComponent,
    ) -> ArchitectureComponentSnapshot:
        return ArchitectureComponentSnapshot(
            component_code=component.component_code,
            name=component.name,
            component_type=component.component_type,
            description=component.description,
            responsibilities=list(component.responsibilities or []),
            technology=component.technology or "",
        )

    @staticmethod
    def _relationship_snapshot(
        relationship: ComponentRelationship,
        component_by_id: Dict[uuid.UUID, ArchitectureComponent],
    ) -> ArchitectureRelationshipSnapshot:
        source = component_by_id.get(relationship.source_component_id)
        target = component_by_id.get(relationship.target_component_id)
        if source is None or target is None:
            raise GenerationContextAssemblyError(
                "The approved architecture contains a component relationship "
                "that references an unknown component."
            )
        return ArchitectureRelationshipSnapshot(
            source_component_code=source.component_code,
            target_component_code=target.component_code,
            relationship_type=relationship.relationship_type,
            description=relationship.description,
        )

    @staticmethod
    def _data_entity_snapshot(
        entity: ArchitectureDataEntity,
    ) -> ArchitectureDataEntitySnapshot:
        return ArchitectureDataEntitySnapshot(
            entity_code=entity.entity_code,
            name=entity.name,
            description=entity.description,
            attributes=dict(entity.attributes or {}),
        )

    @staticmethod
    def _api_snapshot(api: ArchitectureApi) -> ArchitectureApiSnapshot:
        return ArchitectureApiSnapshot(
            api_code=api.api_code,
            name=api.name,
            method=api.method,
            path=api.path,
            description=api.description,
            authentication_required=api.authentication_required,
        )

    @staticmethod
    def _decision_snapshot(
        decision: ArchitectureDecision,
    ) -> ArchitectureDecisionSnapshot:
        return ArchitectureDecisionSnapshot(
            decision_code=decision.decision_code,
            title=decision.title,
            context=decision.context,
            decision=decision.decision,
            rationale=decision.rationale,
            alternatives=decision.alternatives,
            consequences=decision.consequences,
        )

    def _plan_snapshot(self, plan: ProjectPlan) -> ProjectPlanSnapshot:
        milestone_by_id: Dict[uuid.UUID, ProjectMilestone] = {
            milestone.id: milestone
            for milestone in plan.milestones
        }
        epic_by_id: Dict[uuid.UUID, ProjectEpic] = {
            epic.id: epic
            for epic in plan.epics
        }
        task_by_id: Dict[uuid.UUID, ProjectTask] = {
            task.id: task
            for task in plan.tasks
        }

        milestones = [
            PlanMilestoneSnapshot(
                code=milestone.milestone_code,
                name=milestone.name,
                description=milestone.description,
                order_index=milestone.order_index,
            )
            for milestone in sorted(
                plan.milestones,
                key=lambda m: (m.order_index, m.milestone_code),
            )
        ]

        epics = []
        for epic in sorted(
            plan.epics,
            key=lambda e: (e.order_index, e.epic_code),
        ):
            owning_milestone = (
                milestone_by_id.get(epic.milestone_id)
                if epic.milestone_id is not None
                else None
            )
            if owning_milestone is None:
                raise GenerationContextAssemblyError(
                    f"Epic {epic.epic_code!r} has no owning milestone in the "
                    "approved project plan."
                )
            epics.append(
                PlanEpicSnapshot(
                    code=epic.epic_code,
                    name=epic.name,
                    description=epic.description,
                    priority=epic.priority,
                    milestone_code=owning_milestone.milestone_code,
                    order_index=epic.order_index,
                )
            )

        tasks = []
        for task in sorted(
            plan.tasks,
            key=lambda t: (t.order_index, t.task_code),
        ):
            owning_epic = (
                epic_by_id.get(task.epic_id)
                if task.epic_id is not None
                else None
            )
            if owning_epic is None:
                raise GenerationContextAssemblyError(
                    f"Task {task.task_code!r} has no owning epic in the "
                    "approved project plan."
                )
            parent_task = (
                task_by_id.get(task.parent_task_id)
                if task.parent_task_id is not None
                else None
            )
            tasks.append(
                PlanTaskSnapshot(
                    code=task.task_code,
                    title=task.title,
                    description=task.description,
                    task_type=task.task_type,
                    priority=task.priority,
                    epic_code=owning_epic.epic_code,
                    parent_task_code=(
                        parent_task.task_code
                        if parent_task is not None
                        else None
                    ),
                    estimated_effort=task.estimated_effort,
                    effort_unit=task.effort_unit,
                    order_index=task.order_index,
                )
            )

        dependencies = []
        for dependency in plan.dependencies:
            predecessor = task_by_id.get(dependency.predecessor_task_id)
            successor = task_by_id.get(dependency.successor_task_id)
            if predecessor is None or successor is None:
                raise GenerationContextAssemblyError(
                    "The approved project plan contains a task dependency "
                    "referencing an unknown task."
                )
            dependencies.append(
                PlanDependencySnapshot(
                    predecessor_task_code=predecessor.task_code,
                    successor_task_code=successor.task_code,
                    dependency_type=dependency.dependency_type,
                    description=dependency.description,
                )
            )
        dependencies.sort(
            key=lambda snapshot: (
                snapshot.predecessor_task_code,
                snapshot.successor_task_code,
                snapshot.dependency_type,
            )
        )

        return ProjectPlanSnapshot(
            plan_id=str(plan.id),
            plan_version=str(plan.version),
            title=plan.title,
            description=plan.description,
            milestones=milestones,
            epics=epics,
            tasks=tasks,
            dependencies=dependencies,
            requirement_mappings=self._requirement_mappings(plan),
            architecture_mappings=self._architecture_mappings(plan),
        )

    def _requirement_mappings(
        self,
        plan: ProjectPlan,
    ) -> List[PlanRequirementMappingSnapshot]:
        """Collapse milestone/epic/task requirement links into per-requirement
        code lists. Iterates milestones -> epics -> tasks so every loaded
        association is guaranteed to be eager-loaded and the traversal is
        deterministic."""
        mapping: Dict[str, Dict[str, set]] = {}
        for milestone in sorted(
            plan.milestones,
            key=lambda m: (m.order_index, m.milestone_code),
        ):
            for requirement in milestone.requirements:
                mapping.setdefault(requirement.requirement_code, {}).setdefault(
                    "milestone_codes", set()
                ).add(milestone.milestone_code)
            for epic in sorted(
                milestone.epics,
                key=lambda e: (e.order_index, e.epic_code),
            ):
                for requirement in epic.requirements:
                    mapping.setdefault(
                        requirement.requirement_code, {}
                    ).setdefault("epic_codes", set()).add(epic.epic_code)
                for task in sorted(
                    epic.tasks,
                    key=lambda t: (t.order_index, t.task_code),
                ):
                    for requirement in task.requirements:
                        mapping.setdefault(
                            requirement.requirement_code, {}
                        ).setdefault("task_codes", set()).add(task.task_code)

        snapshots = []
        for code in sorted(mapping):
            entry = mapping[code]
            snapshots.append(
                PlanRequirementMappingSnapshot(
                    requirement_code=code,
                    milestone_codes=sorted(entry.get("milestone_codes", set())),
                    epic_codes=sorted(entry.get("epic_codes", set())),
                    task_codes=sorted(entry.get("task_codes", set())),
                )
            )
        return snapshots

    def _architecture_mappings(
        self,
        plan: ProjectPlan,
    ) -> List[PlanArchitectureMappingSnapshot]:
        """Collapse task -> component/api/entity links into per-task code
        lists. Only tasks reached through milestones -> epics carry the
        eagerly-loaded architecture associations, and that traversal is
        deterministic."""
        snapshots: List[PlanArchitectureMappingSnapshot] = []
        for milestone in sorted(
            plan.milestones,
            key=lambda m: (m.order_index, m.milestone_code),
        ):
            for epic in sorted(
                milestone.epics,
                key=lambda e: (e.order_index, e.epic_code),
            ):
                for task in sorted(
                    epic.tasks,
                    key=lambda t: (t.order_index, t.task_code),
                ):
                    component_codes = sorted(
                        component.component_code
                        for component in (task.components or ())
                    )
                    api_codes = sorted(
                        api.api_code for api in (task.apis or ())
                    )
                    entity_codes = sorted(
                        entity.entity_code
                        for entity in (task.data_entities or ())
                    )
                    if component_codes or api_codes or entity_codes:
                        snapshots.append(
                            PlanArchitectureMappingSnapshot(
                                task_code=task.task_code,
                                component_codes=component_codes,
                                api_codes=api_codes,
                                data_entity_codes=entity_codes,
                            )
                        )
        return snapshots


# Module-level singleton, consistent with the service-layer convention.
generation_context_service = GenerationContextService()