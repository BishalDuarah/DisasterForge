import uuid
import time
from datetime import datetime, timezone
from typing import Dict, Any, List
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.repositories.plan import PlanRepository
from app.repositories.requirement import RequirementRepository
from app.repositories.architecture import ArchitectureRepository
from app.models.project import Project
from app.models.requirement import Requirement
from app.models.architecture import (
    Architecture,
    ArchitectureComponent,
    ArchitectureDataEntity,
    ArchitectureApi,
    ArchitectureDecision,
    ComponentRelationship,
)
from ai_engine.providers.base import LLMProvider, LLMProviderError
from ai_engine.providers.gemini import GeminiProvider
from ai_engine.providers.mock import MockProvider
from ai_engine.agents.agents import (
    ProjectPlanningAgent,
    ProjectPlanningInput,
    ProjectPlanningResult,
)
from app.models.plan import (
    ProjectPlan,
    ProjectMilestone,
    ProjectEpic,
    ProjectTask,
    ProjectTaskDependency,
    ProjectPlanGeneration,
)
from app.services.plan_validator import PlanValidationError, plan_validator


class PlanNotFoundError(ValueError):
    """Raised when a project-scoped plan does not exist."""
    pass


def get_llm_provider() -> LLMProvider:
    if settings.LLM_PROVIDER == "mock":
        return MockProvider()
    elif settings.LLM_PROVIDER == "gemini":
        return GeminiProvider(
            api_key=settings.LLM_API_KEY,
            model=settings.LLM_MODEL,
            timeout_seconds=60.0,
        )
    else:
        raise ValueError(f"Unsupported LLM provider: {settings.LLM_PROVIDER}")


class ProjectPlanningService:
    def __init__(self) -> None:
        self.plan_repo = PlanRepository()
        self.req_repo = RequirementRepository()
        self.arch_repo = ArchitectureRepository()

    # =================================================================
    # Public entry point
    # =================================================================

    async def generate_project_plan(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        user_request: str,
        user_id: uuid.UUID,
    ) -> Dict[str, Any]:
        """
        Generates a project plan by invoking the ProjectPlanningAgent through
        the existing AI abstraction.

        Lifecycle:
            1. Validate prerequisites (approved requirements & architecture).
            2. Build deterministic input snapshots.
            3. Transaction 1 — create generation record (status=RUNNING), commit.
            4. Invoke ProjectPlanningAgent.
            5. Transaction 2 — update generation record (GENERATED/FAILED), commit.
        """
        # 1. Fetch project
        project = await self._load_project(db, project_id)

        # 2. Prerequisite gating — MUST happen before any AI call
        approved_requirements = await self._load_approved_requirements(db, project_id)
        approved_architecture = await self._load_approved_architecture(db, project_id)

        # 3. Build snapshots (serializable dicts, no secrets)
        req_snapshot = self._build_requirement_snapshot(approved_requirements)
        arch_snapshot = self._build_architecture_snapshot(approved_architecture)

        # 4. Build agent input
        agent_input = ProjectPlanningInput(
            project_name=project.name,
            project_description=project.description or "",
            disaster_type=project.disaster_type or "",
            approved_requirements=req_snapshot,
            approved_architecture=arch_snapshot,
            user_request=user_request,
        )

        input_payload = {
            "project_name": project.name,
            "project_description": project.description or "",
            "disaster_type": project.disaster_type or "",
            "user_request": user_request,
        }

        # 5. Transaction 1: create RUNNING generation record
        provider = get_llm_provider()
        agent = ProjectPlanningAgent(provider)

        gen_record = await self.plan_repo.create_generation(
            db=db,
            project_id=project_id,
            source_architecture_id=approved_architecture.id,
            source_architecture_version=approved_architecture.version,
            agent_type=agent.identity.name,
            agent_version=agent.agent_version,
            prompt_version=agent.prompt_version,
            model_provider=settings.LLM_PROVIDER,
            model_name=settings.LLM_MODEL,
            input_payload=input_payload,
            approved_requirement_snapshot=req_snapshot,
            approved_architecture_snapshot=arch_snapshot,
            created_by=user_id,
        )
        await db.commit()
        gen_id = gen_record.id

        # 6. AI execution (outside transaction)
        start_time = time.time()
        try:
            result = await agent.execute(agent_input)
            latency_ms = int((time.time() - start_time) * 1000)

            metadata = result.__dict__.get("_metadata", {})
            result_dict = result.model_dump()

            # 7. Transaction 2: persist success
            await self._persist_generation_success(
                db=db,
                project_id=project_id,
                gen_id=gen_id,
                result_dict=result_dict,
                latency_ms=latency_ms,
                metadata=metadata,
            )

            return {
                "generation_id": str(gen_id),
                "status": "GENERATED",
                "agent_type": agent.identity.name,
                "agent_version": agent.agent_version,
                "model_provider": settings.LLM_PROVIDER,
                "model_name": settings.LLM_MODEL,
                "latency_ms": latency_ms,
                "planning_result": result_dict,
                "requirement_snapshot": req_snapshot,
                "architecture_snapshot": arch_snapshot,
            }

        except Exception as exc:
            latency_ms = int((time.time() - start_time) * 1000)
            await self._persist_generation_failure(
                db=db, project_id=project_id, gen_id=gen_id, exc=exc, latency_ms=latency_ms
            )
            raise exc

    # =================================================================
    # Persistence entry point (Sprint 4.3C)
    # =================================================================

    async def persist_project_plan(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
        planning_result: ProjectPlanningResult,
        created_by: uuid.UUID,
    ) -> ProjectPlan:
        """
        Persists a successful ProjectPlanningResult into the versioned plan
        hierarchy (plan -> milestones -> epics -> tasks -> dependencies)
        including requirement and architecture traceability.

        Behavior:
          - Deterministic version allocation: no plans -> v1, latest N -> N+1.
          - Approved plans are never modified; a new version is always created.
          - The generation record (Sprint 4.3B) is linked to the created plan.
          - Persistence is atomic: any failure rolls back the whole hierarchy.

        Raises ValueError for duplicate persistence of the same generation.
        """
        # 0. Load prerequisite context (approved requirements + architecture)
        approved_requirements = await self._load_approved_requirements(db, project_id)
        approved_architecture = await self._load_approved_architecture(db, project_id)

        # 1. Load generation record and guard against duplicate persistence
        gen_record = await self.plan_repo.get_generation_by_id(
            db, project_id, generation_id
        )
        if gen_record is None:
            raise ValueError("Generation record not found.")
        if gen_record.plan_id is not None:
            raise ValueError(
                "This generation has already been persisted to a plan."
            )

        try:
            return await self._persist_plan_hierarchy(
                db=db,
                project_id=project_id,
                planning_result=planning_result,
                created_by=created_by,
                approved_requirements=approved_requirements,
                approved_architecture=approved_architecture,
                gen_record=gen_record,
            )
        except Exception:
            await db.rollback()
            raise

    async def _persist_plan_hierarchy(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        planning_result: ProjectPlanningResult,
        created_by: uuid.UUID,
        approved_requirements: List[Requirement],
        approved_architecture: Architecture,
        gen_record: ProjectPlanGeneration,
    ) -> ProjectPlan:
        # 1. Build lookup maps for requirement/architecture traceability codes
        req_by_code = {r.requirement_code: r for r in approved_requirements}
        component_by_code = {c.component_code: c for c in approved_architecture.components}
        api_by_code = {a.api_code: a for a in approved_architecture.apis}
        entity_by_code = {e.entity_code: e for e in approved_architecture.data_entities}

        # 2. Determine the next plan version
        max_version = await self.plan_repo.get_max_version(db, project_id)
        next_version = max_version + 1

        # 3. Precompute traceability associations so they can be assigned to
        # freshly-created ORM objects directly (avoiding lazy-load on appends).
        milestone_reqs: Dict[str, List[Requirement]] = {}
        epic_reqs: Dict[str, List[Requirement]] = {}
        task_reqs: Dict[str, List[Requirement]] = {}
        task_comps: Dict[str, List[Any]] = {}
        task_apis: Dict[str, List[Any]] = {}
        task_entities: Dict[str, List[Any]] = {}

        for rm in planning_result.requirement_mappings:
            req = req_by_code.get(rm.requirement_code)
            if req is None:
                raise ValueError(
                    f"Requirement mapping references unapproved requirement "
                    f"'{rm.requirement_code}'."
                )
            for m_code in rm.milestone_codes:
                milestone_reqs.setdefault(m_code, []).append(req)
            for e_code in rm.epic_codes:
                epic_reqs.setdefault(e_code, []).append(req)
            for t_code in rm.task_codes:
                task_reqs.setdefault(t_code, []).append(req)

        for am in planning_result.architecture_mappings:
            task_code = am.task_code
            task_comps.setdefault(task_code, []).extend(
                component_by_code[c] for c in am.component_codes if c in component_by_code
            )
            task_apis.setdefault(task_code, []).extend(
                api_by_code[a] for a in am.api_codes if a in api_by_code
            )
            task_entities.setdefault(task_code, []).extend(
                entity_by_code[e] for e in am.data_entity_codes if e in entity_by_code
            )

        # 4. Create the ProjectPlan record
        plan = ProjectPlan(
            project_id=project_id,
            version=next_version,
            title=planning_result.plan_title,
            description=planning_result.plan_summary,
            status="DRAFT",
            source="AI_GENERATED",
            source_architecture_id=approved_architecture.id,
            source_architecture_version=approved_architecture.version,
            created_by=created_by,
        )
        db.add(plan)
        await db.flush()

        # 5. Persist milestones
        milestone_by_code: Dict[str, ProjectMilestone] = {}
        for m in planning_result.milestones:
            milestone = ProjectMilestone(
                plan_id=plan.id,
                milestone_code=m.code,
                name=m.name,
                description=m.description,
                order_index=m.order_index,
                target_description=m.description,
                source="AI_GENERATED",
                requirements=milestone_reqs.get(m.code, []),
            )
            db.add(milestone)
            milestone_by_code[m.code] = milestone
        await db.flush()

        # 6. Persist epics
        epic_by_code: Dict[str, ProjectEpic] = {}
        for e in planning_result.epics:
            milestone = milestone_by_code.get(e.milestone_code)
            if milestone is None:
                raise ValueError(
                    f"Epic '{e.code}' references unknown milestone '{e.milestone_code}'."
                )
            epic = ProjectEpic(
                plan_id=plan.id,
                milestone_id=milestone.id,
                epic_code=e.code,
                name=e.name,
                description=e.description,
                priority=e.priority,
                order_index=e.order_index,
                source="AI_GENERATED",
                requirements=epic_reqs.get(e.code, []),
            )
            db.add(epic)
            epic_by_code[e.code] = epic
        await db.flush()

        # 7. Persist tasks (parent relationships resolved later)
        task_by_code: Dict[str, ProjectTask] = {}
        for t in planning_result.tasks:
            epic = epic_by_code.get(t.epic_code)
            if epic is None:
                raise ValueError(
                    f"Task '{t.code}' references unknown epic '{t.epic_code}'."
                )
            task = ProjectTask(
                plan_id=plan.id,
                epic_id=epic.id,
                parent_task_id=None,
                task_code=t.code,
                title=t.title,
                description=t.description,
                task_type=t.task_type,
                priority=t.priority,
                status="TODO",
                estimated_effort=t.estimated_effort,
                effort_unit=t.effort_unit,
                order_index=t.order_index,
                source="AI_GENERATED",
                requirements=task_reqs.get(t.code, []),
                components=task_comps.get(t.code, []),
                apis=task_apis.get(t.code, []),
                data_entities=task_entities.get(t.code, []),
            )
            db.add(task)
            task_by_code[t.code] = task
        await db.flush()

        # 8. Resolve parent task relationships using task codes
        for t in planning_result.tasks:
            if t.parent_task_code:
                parent = task_by_code.get(t.parent_task_code)
                if parent is None:
                    raise ValueError(
                        f"Task '{t.code}' references unknown parent task "
                        f"'{t.parent_task_code}'."
                    )
                task_by_code[t.code].parent_task_id = parent.id

        # 9. Persist task dependencies
        for d in planning_result.dependencies:
            pred = task_by_code.get(d.predecessor_task_code)
            succ = task_by_code.get(d.successor_task_code)
            if pred is None or succ is None:
                raise ValueError(
                    f"Dependency references unknown task code: "
                    f"{d.predecessor_task_code} -> {d.successor_task_code}."
                )
            dep = ProjectTaskDependency(
                plan_id=plan.id,
                predecessor_task_id=pred.id,
                successor_task_id=succ.id,
                dependency_type=d.dependency_type,
                description=d.description,
            )
            db.add(dep)

        # 10. Link the generation record to the resulting plan
        gen_record.plan_id = plan.id
        await db.flush()

        # 10b. Business validation of the complete hierarchy before the final
        # commit. This is read-only and runs in the same transaction so a
        # violation rolls back the whole hierarchy.
        await plan_validator.validate_plan(db, plan)

        # 11. Commit atomically
        await db.commit()

        return plan

    # =================================================================
    # Prerequisite validation
    # =================================================================

    async def _load_project(self, db: AsyncSession, project_id: uuid.UUID) -> Project:
        project = await db.get(Project, project_id)
        if not project:
            raise ValueError("Project not found.")
        return project

    async def _load_approved_requirements(
        self, db: AsyncSession, project_id: uuid.UUID
    ) -> List[Requirement]:
        reqs = await self.req_repo.list_for_project(
            db=db, project_id=project_id, status_filter="APPROVED"
        )
        if not reqs:
            raise ValueError(
                "Project planning requires at least one approved requirement."
            )
        return reqs

    async def _load_approved_architecture(
        self, db: AsyncSession, project_id: uuid.UUID
    ) -> Architecture:
        architectures = await self.arch_repo.list_for_project(db=db, project_id=project_id)
        approved = [a for a in architectures if a.status == "APPROVED"]
        if not approved:
            raise ValueError(
                "Project planning requires an approved architecture."
            )
        return approved[0]

    # =================================================================
    # Snapshot construction
    # =================================================================

    @staticmethod
    def _build_requirement_snapshot(
        requirements: List[Requirement],
    ) -> List[Dict[str, Any]]:
        snapshot: List[Dict[str, Any]] = []
        for req in requirements:
            snapshot.append(
                {
                    "id": str(req.id),
                    "requirement_code": req.requirement_code,
                    "title": req.title,
                    "description": req.description,
                    "requirement_type": req.requirement_type,
                    "priority": req.priority,
                }
            )
        return snapshot

    @staticmethod
    def _build_architecture_snapshot(
        architecture: Architecture,
    ) -> Dict[str, Any]:
        components = []
        for comp in architecture.components:
            components.append(
                {
                    "component_code": comp.component_code,
                    "name": comp.name,
                    "component_type": comp.component_type,
                    "description": comp.description,
                    "responsibilities": comp.responsibilities,
                    "technology": comp.technology,
                }
            )

        relationships = []
        for rel in architecture.component_relationships:
            relationships.append(
                {
                    "source_component_code": _resolve_component_code(
                        architecture.components, rel.source_component_id
                    ),
                    "target_component_code": _resolve_component_code(
                        architecture.components, rel.target_component_id
                    ),
                    "relationship_type": rel.relationship_type,
                    "description": rel.description,
                }
            )

        data_entities = []
        for ent in architecture.data_entities:
            data_entities.append(
                {
                    "entity_code": ent.entity_code,
                    "name": ent.name,
                    "description": ent.description,
                    "attributes": ent.attributes,
                }
            )

        apis = []
        for api in architecture.apis:
            apis.append(
                {
                    "api_code": api.api_code,
                    "name": api.name,
                    "method": api.method,
                    "path": api.path,
                    "description": api.description,
                    "authentication_required": api.authentication_required,
                }
            )

        decisions = []
        for dec in architecture.decisions:
            decisions.append(
                {
                    "decision_code": dec.decision_code,
                    "title": dec.title,
                    "context": dec.context,
                    "decision": dec.decision,
                    "rationale": dec.rationale,
                    "alternatives": dec.alternatives,
                    "consequences": dec.consequences,
                }
            )

        requirement_mappings = []
        for comp in architecture.components:
            for req in comp.requirements:
                requirement_mappings.append(
                    {
                        "artifact_code": comp.component_code,
                        "requirement_code": req.requirement_code,
                    }
                )
        for ent in architecture.data_entities:
            for req in ent.requirements:
                requirement_mappings.append(
                    {
                        "artifact_code": ent.entity_code,
                        "requirement_code": req.requirement_code,
                    }
                )
        for api in architecture.apis:
            for req in api.requirements:
                requirement_mappings.append(
                    {
                        "artifact_code": api.api_code,
                        "requirement_code": req.requirement_code,
                    }
                )
        for dec in architecture.decisions:
            for req in dec.requirements:
                requirement_mappings.append(
                    {
                        "artifact_code": dec.decision_code,
                        "requirement_code": req.requirement_code,
                    }
                )

        return {
            "architecture_id": str(architecture.id),
            "version": architecture.version,
            "architecture_style": architecture.architecture_style,
            "title": architecture.title,
            "description": architecture.description,
            "components": components,
            "component_relationships": relationships,
            "data_entities": data_entities,
            "apis": apis,
            "architecture_decisions": decisions,
            "requirement_mappings": requirement_mappings,
        }

    # =================================================================
    # Generation persistence (two-phase)
    # =================================================================

    async def _persist_generation_success(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        gen_id: uuid.UUID,
        result_dict: Dict[str, Any],
        latency_ms: int,
        metadata: Dict[str, Any],
    ) -> None:
        gen_record = await self.plan_repo.get_generation_by_id(
            db, project_id, gen_id
        )
        if not gen_record:
            return

        await self.plan_repo.update_generation(
            db=db,
            db_obj=gen_record,
            status="GENERATED",
            output_payload=result_dict,
            latency_ms=latency_ms,
            input_tokens=metadata.get("input_tokens"),
            output_tokens=metadata.get("output_tokens"),
            total_tokens=metadata.get("total_tokens"),
        )
        await db.commit()

    # =================================================================
    # Sprint 4.4D — Status transitions
    # =================================================================

    async def transition_plan_status(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        plan_id: uuid.UUID,
        target_status: str,
        user_id: uuid.UUID,
    ) -> ProjectPlan:
        """
        Transition a ProjectPlan through its lifecycle status.

        Valid transitions:
            DRAFT → IN_REVIEW
            IN_REVIEW → APPROVED
            IN_REVIEW → REJECTED

        All other transitions are rejected with ValueError.

        On approval, runs full plan validation. If validation fails the plan
        stays in IN_REVIEW and the error is raised.
        """
        plan = await self.plan_repo.get_plan_by_id(db, project_id, plan_id)
        if plan is None:
            raise PlanNotFoundError("Plan not found.")

        VALID_TRANSITIONS = {
            "DRAFT": "IN_REVIEW",
            "IN_REVIEW": {"APPROVED", "REJECTED"},
        }

        allowed = VALID_TRANSITIONS.get(plan.status)
        if allowed is None:
            raise ValueError(
                f"Plan in status '{plan.status}' cannot be transitioned."
            )
        if isinstance(allowed, set):
            if target_status not in allowed:
                raise ValueError(
                    f"Cannot transition from '{plan.status}' to '{target_status}'."
                )
        else:
            if target_status != allowed:
                raise ValueError(
                    f"Cannot transition from '{plan.status}' to '{target_status}'."
                )

        now = datetime.now(timezone.utc)

        if target_status == "APPROVED":
            plan.status = "APPROVED"
            plan.approved_by = user_id
            plan.approved_at = now
            await db.flush()
            try:
                await plan_validator.validate_plan(db, plan)
            except PlanValidationError:
                plan.status = "IN_REVIEW"
                plan.approved_by = None
                plan.approved_at = None
                await db.flush()
                raise
        else:
            plan.status = target_status

        await db.commit()
        await db.refresh(plan)
        return plan

    async def _persist_generation_failure(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        gen_id: uuid.UUID,
        exc: Exception,
        latency_ms: int,
    ) -> None:
        gen_record = await self.plan_repo.get_generation_by_id(
            db, project_id, gen_id
        )
        if not gen_record:
            return

        error_code = exc.__class__.__name__
        error_msg = str(exc)[:900]

        await self.plan_repo.update_generation(
            db=db,
            db_obj=gen_record,
            status="FAILED",
            latency_ms=latency_ms,
            error_code=error_code,
            error_message=error_msg,
        )
        await db.commit()


# =====================================================================
# Module-level singleton
# =====================================================================

project_planning_service = ProjectPlanningService()


# =====================================================================
# Helper
# =====================================================================

def _resolve_component_code(
    components: List[ArchitectureComponent], component_id: uuid.UUID
) -> str:
    for comp in components:
        if comp.id == component_id:
            return comp.component_code
    return ""
