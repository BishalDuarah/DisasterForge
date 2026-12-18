"""
PlanValidator — Business validation and graph-integrity layer for ProjectPlans.

This module is READ-ONLY. It never mutates persisted data.
All validation errors are raised as ValueError with deterministic,
business-level messages (no stack traces, no DB internals).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy import select, and_

from app.models.plan import (
    ProjectPlan,
    ProjectMilestone,
    ProjectEpic,
    ProjectTask,
    ProjectTaskDependency,
)
from app.models.requirement import Requirement
from app.models.architecture import (
    Architecture,
    ArchitectureComponent,
    ArchitectureApi,
    ArchitectureDataEntity,
)


class PlanValidationError(ValueError):
    """Business-level validation error for project plans."""
    pass


class PlanValidator:
    """
    Validates business rules and graph integrity for a persisted ProjectPlan.

    All methods are async (database reads) and read-only.
    Raises PlanValidationError for any violated invariant.
    """

    async def validate_plan(
        self,
        db: AsyncSession,
        plan: ProjectPlan,
    ) -> None:
        """
        Run the full validation pipeline on a persisted plan.

        Validation order:
            1. Project ownership of all plan artifacts
            2. Source requirement/architecture approval
            3. Artifact existence
            4. Parent-task graph integrity
            5. Dependency graph integrity (DAG)
            6. Cross-plan integrity
            7. Traceability integrity
            8. Plan status / immutability rules
        """
        # Load all relationships eagerly so we work on in-memory data
        await db.refresh(plan, [
            "milestones", "epics", "tasks", "dependencies", "generations",
        ])

        # Load sub-relationships for tasks
        for task in plan.tasks:
            await db.refresh(task, ["requirements", "components", "apis", "data_entities"])

        for epic in plan.epics:
            await db.refresh(epic, ["requirements"])

        for milestone in plan.milestones:
            await db.refresh(milestone, ["requirements"])

        # 1. Project ownership
        self._validate_project_ownership(plan)

        # 2. Source artifact approval
        await self._validate_source_artifacts(db, plan)

        # 3. Parent-task graph integrity
        self._validate_parent_task_graph(plan)

        # 4. Dependency graph integrity (DAG)
        self._validate_dependency_graph(plan)

        # 5. Cross-plan integrity (parent + dependency edges)
        self._validate_cross_plan_integrity(plan)

        # 6. Traceability integrity
        await self._validate_traceability(db, plan)

        # 7. Plan status / immutability
        self._validate_plan_immutability(plan)

    # =================================================================
    # 1. Project Ownership
    # =================================================================

    def _validate_project_ownership(self, plan: ProjectPlan) -> None:
        """All plan artifacts must belong to the same project via the plan FK chain."""
        plan_project = plan.project_id

        for milestone in plan.milestones:
            if milestone.plan_id != plan.id:
                raise PlanValidationError(
                    f"Milestone '{milestone.milestone_code}' belongs to a different plan."
                )

        for epic in plan.epics:
            if epic.plan_id != plan.id:
                raise PlanValidationError(
                    f"Epic '{epic.epic_code}' belongs to a different plan."
                )

        for task in plan.tasks:
            if task.plan_id != plan.id:
                raise PlanValidationError(
                    f"Task '{task.task_code}' belongs to a different plan."
                )

        for dep in plan.dependencies:
            if dep.plan_id != plan.id:
                raise PlanValidationError(
                    f"Dependency '{dep.predecessor_task_id}->{dep.successor_task_id}' "
                    f"belongs to a different plan."
                )

    # =================================================================
    # 2. Source Artifact Approval
    # =================================================================

    async def _validate_source_artifacts(
        self,
        db: AsyncSession,
        plan: ProjectPlan,
    ) -> None:
        """
        The plan's source architecture must be APPROVED.
        The generation context's approved requirements must all be APPROVED
        and belong to the same project.
        """
        # Validate source architecture
        arch = await db.get(Architecture, plan.source_architecture_id)
        if arch is None:
            raise PlanValidationError(
                f"Source architecture '{plan.source_architecture_id}' not found."
            )
        if arch.project_id != plan.project_id:
            raise PlanValidationError(
                f"Source architecture belongs to project '{arch.project_id}', "
                f"not the plan's project '{plan.project_id}'."
            )
        if arch.status != "APPROVED":
            raise PlanValidationError(
                f"Source architecture is '{arch.status}', expected 'APPROVED'."
            )

        # Validate generation snapshots — requirements must be approved
        for gen in plan.generations:
            for req_snap in gen.approved_requirement_snapshot:
                req_id = req_snap.get("id")
                if req_id is None:
                    continue
                req = await db.get(Requirement, req_id)
                if req is None:
                    raise PlanValidationError(
                        f"Requirement '{req_snap.get('requirement_code', req_id)}' "
                        f"referenced in generation snapshot not found."
                    )
                if req.project_id != plan.project_id:
                    raise PlanValidationError(
                        f"Requirement '{req.requirement_code}' belongs to project "
                        f"'{req.project_id}', not the plan's project '{plan.project_id}'."
                    )
                if req.status != "APPROVED":
                    raise PlanValidationError(
                        f"Requirement '{req.requirement_code}' is '{req.status}', "
                        f"expected 'APPROVED'."
                    )

            # Validate generation snapshot — architecture must be approved
            arch_snap = gen.approved_architecture_snapshot
            if arch_snap:
                arch_snap_id = arch_snap.get("architecture_id")
                if arch_snap_id:
                    from uuid import UUID
                    try:
                        arch_snap_uuid = UUID(arch_snap_id)
                    except (ValueError, AttributeError):
                        raise PlanValidationError(
                            "Generation architecture snapshot has invalid architecture_id."
                        )
                    gen_arch = await db.get(Architecture, arch_snap_uuid)
                    if gen_arch is None:
                        raise PlanValidationError(
                            "Architecture referenced in generation snapshot not found."
                        )
                    if gen_arch.project_id != plan.project_id:
                        raise PlanValidationError(
                            f"Architecture in generation snapshot belongs to project "
                            f"'{gen_arch.project_id}', not the plan's project "
                            f"'{plan.project_id}'."
                        )
                    if gen_arch.status != "APPROVED":
                        raise PlanValidationError(
                            f"Architecture in generation snapshot is '{gen_arch.status}', "
                            f"expected 'APPROVED'."
                        )

    # =================================================================
    # 3. Parent-Task Graph Integrity
    # =================================================================

    def _validate_parent_task_graph(self, plan: ProjectPlan) -> None:
        """
        Detect self-parenting and cycles in the parent_task_id graph.
        Uses iterative DFS with three-color marking.
        """
        task_map: Dict = {t.id: t for t in plan.tasks}

        # Build adjacency: task_id -> parent_task_id
        parent_map: Dict = {}
        for task in plan.tasks:
            if task.parent_task_id is not None:
                parent_map[task.id] = task.parent_task_id

        # Check self-parenting
        for task in plan.tasks:
            if task.parent_task_id == task.id:
                raise PlanValidationError(
                    f"Task '{task.task_code}' cannot be its own parent."
                )

        # Check parent references exist within the plan
        for task in plan.tasks:
            if task.parent_task_id is not None and task.parent_task_id not in task_map:
                raise PlanValidationError(
                    f"Task '{task.task_code}' references parent task "
                    f"'{task.parent_task_id}' which does not exist in this plan."
                )

        # Cycle detection using iterative DFS (three-color)
        WHITE, GRAY, BLACK = 0, 1, 2
        color: Dict[str, int] = {t.id: WHITE for t in plan.tasks}
        code_by_id = {t.id: t.task_code for t in plan.tasks}

        for task in plan.tasks:
            if color[task.id] != WHITE:
                continue
            stack: List[Tuple[str, List[str]]] = [(task.id, [])]
            while stack:
                node_id, path = stack[-1]
                if color[node_id] == WHITE:
                    color[node_id] = GRAY
                    parent_id = parent_map.get(node_id)
                    if parent_id is None:
                        color[node_id] = BLACK
                        stack.pop()
                    elif color[parent_id] == WHITE:
                        stack.append((parent_id, path + [code_by_id[node_id]]))
                    elif color[parent_id] == GRAY:
                        cycle_start = code_by_id[parent_id]
                        cycle_path = path + [code_by_id[node_id], cycle_start]
                        cycle_str = " -> ".join(cycle_path)
                        raise PlanValidationError(
                            f"Parent task cycle detected: {cycle_str}"
                        )
                    else:
                        color[node_id] = BLACK
                        stack.pop()
                else:
                    if color[node_id] == GRAY:
                        color[node_id] = BLACK
                    stack.pop()

    # =================================================================
    # 4. Dependency Graph Integrity (DAG)
    # =================================================================

    def _validate_dependency_graph(self, plan: ProjectPlan) -> None:
        """
        Validate that task dependencies form a DAG (no cycles).
        Uses Kahn's algorithm (topological sort).
        """
        task_map = {t.id: t for t in plan.tasks}
        code_by_id = {t.id: t.task_code for t in plan.tasks}

        # Check self-dependencies
        for dep in plan.dependencies:
            if dep.predecessor_task_id == dep.successor_task_id:
                pred_code = code_by_id.get(
                    dep.predecessor_task_id, str(dep.predecessor_task_id)
                )
                raise PlanValidationError(
                    f"Task '{pred_code}' has a self-dependency."
                )

        # Check both tasks exist in the plan
        for dep in plan.dependencies:
            if dep.predecessor_task_id not in task_map:
                raise PlanValidationError(
                    f"Dependency references predecessor task "
                    f"'{dep.predecessor_task_id}' not in this plan."
                )
            if dep.successor_task_id not in task_map:
                raise PlanValidationError(
                    f"Dependency references successor task "
                    f"'{dep.successor_task_id}' not in this plan."
                )

        # Kahn's algorithm for cycle detection
        task_ids = {t.id for t in plan.tasks}
        in_degree: Dict[str, int] = {t.id: 0 for t in plan.tasks}
        adj: Dict[str, List[str]] = {t.id: [] for t in plan.tasks}

        for dep in plan.dependencies:
            if dep.predecessor_task_id in task_ids and dep.successor_task_id in task_ids:
                adj[dep.predecessor_task_id].append(dep.successor_task_id)
                in_degree[dep.successor_task_id] += 1

        queue = [tid for tid, deg in in_degree.items() if deg == 0]
        visited_count = 0

        while queue:
            node = queue.pop(0)
            visited_count += 1
            for neighbor in adj[node]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if visited_count != len(task_ids):
            # Find nodes in the cycle for a useful error message
            cycle_nodes = [tid for tid, deg in in_degree.items() if deg > 0]
            cycle_codes = [code_by_id[tid] for tid in cycle_nodes]
            cycle_str = " -> ".join(cycle_codes) + " -> " + cycle_codes[0]
            raise PlanValidationError(
                f"Task dependency cycle detected: {cycle_str}"
            )

    # =================================================================
    # 5. Cross-Plan Integrity
    # =================================================================

    def _validate_cross_plan_integrity(self, plan: ProjectPlan) -> None:
        """
        All parent-task and dependency edges must stay inside the same plan.
        """
        task_ids = {t.id for t in plan.tasks}

        for task in plan.tasks:
            if task.parent_task_id is not None and task.parent_task_id not in task_ids:
                raise PlanValidationError(
                    f"Task '{task.task_code}' parent relationship crosses "
                    f"ProjectPlan boundaries."
                )

        for dep in plan.dependencies:
            if dep.predecessor_task_id not in task_ids:
                raise PlanValidationError(
                    f"Task dependency crosses ProjectPlan boundaries "
                    f"(predecessor '{dep.predecessor_task_id}' not in plan)."
                )
            if dep.successor_task_id not in task_ids:
                raise PlanValidationError(
                    f"Task dependency crosses ProjectPlan boundaries "
                    f"(successor '{dep.successor_task_id}' not in plan)."
                )

    # =================================================================
    # 6. Traceability Integrity
    # =================================================================

    async def _validate_traceability(
        self,
        db: AsyncSession,
        plan: ProjectPlan,
    ) -> None:
        """
        Validate that all traceability mappings reference artifacts from the
        same project's approved sources.
        """
        code_by_id = {t.id: t.task_code for t in plan.tasks}

        # Collect all unique requirement IDs across the plan
        all_req_ids: Set = set()
        for task in plan.tasks:
            for req in task.requirements:
                all_req_ids.add(req.id)
        for epic in plan.epics:
            for req in epic.requirements:
                all_req_ids.add(req.id)
        for milestone in plan.milestones:
            for req in milestone.requirements:
                all_req_ids.add(req.id)

        # Validate each requirement
        for req_id in all_req_ids:
            req = await db.get(Requirement, req_id)
            if req is None:
                raise PlanValidationError(
                    f"Requirement '{req_id}' referenced in traceability mapping "
                    f"does not exist."
                )
            if req.project_id != plan.project_id:
                raise PlanValidationError(
                    f"Requirement '{req.requirement_code}' belongs to another project."
                )
            if req.status != "APPROVED":
                raise PlanValidationError(
                    f"Requirement '{req.requirement_code}' is not approved."
                )

        # Collect all unique architecture component/API/entity IDs across tasks
        all_comp_ids: Set = set()
        all_api_ids: Set = set()
        all_entity_ids: Set = set()
        for task in plan.tasks:
            for comp in task.components:
                all_comp_ids.add(comp.id)
            for api in task.apis:
                all_api_ids.add(api.id)
            for entity in task.data_entities:
                all_entity_ids.add(entity.id)

        # Validate architecture components
        for comp_id in all_comp_ids:
            comp = await db.get(ArchitectureComponent, comp_id)
            if comp is None:
                raise PlanValidationError(
                    f"Architecture component '{comp_id}' does not exist."
                )
            arch = await db.get(Architecture, comp.architecture_id)
            if arch is None:
                raise PlanValidationError(
                    f"Architecture for component '{comp.component_code}' not found."
                )
            if arch.id != plan.source_architecture_id:
                raise PlanValidationError(
                    f"Architecture component '{comp.component_code}' does not belong "
                    f"to the approved architecture."
                )
            if arch.project_id != plan.project_id:
                raise PlanValidationError(
                    f"Architecture component '{comp.component_code}' belongs to "
                    f"another project."
                )
            if arch.status != "APPROVED":
                raise PlanValidationError(
                    f"Architecture containing component '{comp.component_code}' "
                    f"is not approved."
                )

        # Validate architecture APIs
        for api_id in all_api_ids:
            api = await db.get(ArchitectureApi, api_id)
            if api is None:
                raise PlanValidationError(
                    f"Architecture API '{api_id}' does not exist."
                )
            arch = await db.get(Architecture, api.architecture_id)
            if arch is None:
                raise PlanValidationError(
                    f"Architecture for API '{api.api_code}' not found."
                )
            if arch.id != plan.source_architecture_id:
                raise PlanValidationError(
                    f"Architecture API '{api.api_code}' does not belong "
                    f"to the approved architecture."
                )
            if arch.project_id != plan.project_id:
                raise PlanValidationError(
                    f"Architecture API '{api.api_code}' belongs to another project."
                )
            if arch.status != "APPROVED":
                raise PlanValidationError(
                    f"Architecture containing API '{api.api_code}' is not approved."
                )

        # Validate architecture data entities
        for entity_id in all_entity_ids:
            entity = await db.get(ArchitectureDataEntity, entity_id)
            if entity is None:
                raise PlanValidationError(
                    f"Architecture data entity '{entity_id}' does not exist."
                )
            arch = await db.get(Architecture, entity.architecture_id)
            if arch is None:
                raise PlanValidationError(
                    f"Architecture for data entity '{entity.entity_code}' not found."
                )
            if arch.id != plan.source_architecture_id:
                raise PlanValidationError(
                    f"Architecture data entity '{entity.entity_code}' does not "
                    f"belong to the approved architecture."
                )
            if arch.project_id != plan.project_id:
                raise PlanValidationError(
                    f"Architecture data entity '{entity.entity_code}' belongs to "
                    f"another project."
                )
            if arch.status != "APPROVED":
                raise PlanValidationError(
                    f"Architecture containing data entity '{entity.entity_code}' "
                    f"is not approved."
                )

    # =================================================================
    # 7. Plan Immutability / Status Transitions
    # =================================================================

    def _validate_plan_immutability(self, plan: ProjectPlan) -> None:
        """
        An APPROVED plan must not be mutated.
        Currently we validate the plan's status is consistent and no
        operation should modify an APPROVED plan.

        The actual mutation guard is a caller responsibility — this method
        documents and enforces the expected status invariants.
        """
        valid_statuses = {"DRAFT", "IN_REVIEW", "APPROVED", "REJECTED"}
        if plan.status not in valid_statuses:
            raise PlanValidationError(
                f"Plan has invalid status '{plan.status}'. "
                f"Valid statuses: {', '.join(sorted(valid_statuses))}."
            )

    @staticmethod
    def can_mutate_plan(plan: ProjectPlan) -> bool:
        """
        Returns True if the plan is in a state that permits mutation.
        APPROVED and REJECTED plans are immutable.
        """
        return plan.status in ("DRAFT", "IN_REVIEW")

    @staticmethod
    def assert_plan_mutable(plan: ProjectPlan) -> None:
        """
        Raises PlanValidationError if the plan cannot be mutated.
        Call this before any mutation operation on a plan.
        """
        if plan.status == "APPROVED":
            raise PlanValidationError(
                "Cannot modify an APPROVED project plan."
            )
        if plan.status == "REJECTED":
            raise PlanValidationError(
                "Cannot modify a REJECTED project plan."
            )


# Module-level singleton
plan_validator = PlanValidator()
