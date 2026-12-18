import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.models.requirement import Requirement
from app.models.user_story import UserStory, AcceptanceCriterion
from app.models.actor import ProjectActor
from app.models.use_case import UseCase
from app.models.generation import RequirementGeneration
from app.models.project import Project
from app.schemas.requirement import RequirementCreate, RequirementUpdate

class RequirementRepository:
    @staticmethod
    def _apply_refresh(stmt, refresh: bool):
        if refresh:
            return stmt.execution_options(populate_existing=True)
        return stmt

    async def get_by_id(self, db: AsyncSession, req_id: uuid.UUID, refresh: bool = False) -> Requirement | None:
        stmt = self._apply_refresh(select(Requirement).filter(Requirement.id == req_id), refresh)
        res = await db.execute(stmt)
        return res.scalars().first()

    async def get_by_code(self, db: AsyncSession, project_id: uuid.UUID, code: str, refresh: bool = False) -> Requirement | None:
        stmt = self._apply_refresh(select(Requirement).filter(and_(Requirement.project_id == project_id, Requirement.requirement_code == code)), refresh)
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_for_project(self, db: AsyncSession, project_id: uuid.UUID, type_filter: Optional[str] = None, status_filter: Optional[str] = None, priority_filter: Optional[str] = None, refresh: bool = False) -> List[Requirement]:
        stmt = select(Requirement).filter(Requirement.project_id == project_id)
        if type_filter:
            stmt = stmt.filter(Requirement.requirement_type == type_filter)
        if status_filter:
            stmt = stmt.filter(Requirement.status == status_filter)
        if priority_filter:
            stmt = stmt.filter(Requirement.priority == priority_filter)
        stmt = self._apply_refresh(stmt.order_by(Requirement.requirement_code), refresh)
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def lock_project(self, db: AsyncSession, project_id: uuid.UUID) -> uuid.UUID | None:
        stmt = select(Project.id).where(Project.id == project_id).with_for_update()
        res = await db.execute(stmt)
        return res.scalar_one_or_none()

    async def get_project_requirement_state(self, db: AsyncSession, project_id: uuid.UUID, refresh: bool = False) -> List[Dict[str, Any]]:
        stmt = self._apply_refresh(select(Requirement).where(Requirement.project_id == project_id).order_by(Requirement.requirement_code), refresh)
        res = await db.execute(stmt)
        return [self._requirement_state(r) for r in list(res.scalars().all())]

    @staticmethod
    def state_fingerprint(states: List[Dict[str, Any]]) -> str:
        ordered = sorted(states, key=lambda s: (s.get("requirement_code") or "", s.get("id") or ""))
        canonical = json.dumps(ordered, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _requirement_state(req: Requirement) -> Dict[str, Any]:
        return {
            "id": str(req.id),
            "requirement_code": req.requirement_code,
            "title": req.title,
            "description": req.description,
            "requirement_type": req.requirement_type,
            "priority": req.priority,
            "source": req.source,
            "status": req.status,
            "confidence": req.confidence,
            "created_by": str(req.created_by) if req.created_by else None,
            "approved_by": str(req.approved_by) if req.approved_by else None,
            "approved_at": req.approved_at.isoformat() if req.approved_at else None,
            "updated_at": req.updated_at.isoformat() if req.updated_at else None,
        }

    async def has_engineering_dependent_references(self, db: AsyncSession, requirement_id: uuid.UUID) -> bool:
        from app.models.architecture import component_requirements, data_entity_requirements, api_requirements, decision_requirements
        from app.models.plan import task_requirements, epic_requirements, milestone_requirements
        checks = [
            select(component_requirements.c.requirement_id).where(component_requirements.c.requirement_id == requirement_id).limit(1),
            select(data_entity_requirements.c.requirement_id).where(data_entity_requirements.c.requirement_id == requirement_id).limit(1),
            select(api_requirements.c.requirement_id).where(api_requirements.c.requirement_id == requirement_id).limit(1),
            select(decision_requirements.c.requirement_id).where(decision_requirements.c.requirement_id == requirement_id).limit(1),
            select(task_requirements.c.requirement_id).where(task_requirements.c.requirement_id == requirement_id).limit(1),
            select(epic_requirements.c.requirement_id).where(epic_requirements.c.requirement_id == requirement_id).limit(1),
            select(milestone_requirements.c.requirement_id).where(milestone_requirements.c.requirement_id == requirement_id).limit(1),
        ]
        for stmt in checks:
            res = await db.execute(stmt)
            if res.first() is not None:
                return True
        return False

    async def has_metadata_dependent_references(self, db: AsyncSession, requirement_id: uuid.UUID) -> bool:
        from app.models.user_story import UserStory as US
        from app.models.use_case import use_case_requirements
        checks = [
            select(use_case_requirements.c.requirement_id).where(use_case_requirements.c.requirement_id == requirement_id).limit(1),
            select(US.id).where(US.requirement_id == requirement_id).limit(1),
        ]
        for stmt in checks:
            res = await db.execute(stmt)
            if res.first() is not None:
                return True
        return False

    async def has_dependent_references(self, db: AsyncSession, requirement_id: uuid.UUID) -> bool:
        if await self.has_engineering_dependent_references(db, requirement_id):
            return True
        return await self.has_metadata_dependent_references(db, requirement_id)


    async def create(self, db: AsyncSession, project_id: uuid.UUID, obj_in: RequirementCreate, created_by: Optional[uuid.UUID] = None) -> Requirement:
        db_obj = Requirement(project_id=project_id, requirement_code=obj_in.requirement_code.strip(), title=obj_in.title.strip(), description=obj_in.description.strip(), requirement_type=obj_in.requirement_type, priority=obj_in.priority, source=obj_in.source, status=obj_in.status, confidence=obj_in.confidence, created_by=created_by)
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def update(self, db: AsyncSession, db_obj: Requirement, obj_in: RequirementUpdate) -> Requirement:
        if obj_in.title is not None:
            db_obj.title = obj_in.title.strip()
        if obj_in.description is not None:
            db_obj.description = obj_in.description.strip()
        if obj_in.requirement_type is not None:
            db_obj.requirement_type = obj_in.requirement_type
        if obj_in.priority is not None:
            db_obj.priority = obj_in.priority
        if obj_in.status is not None:
            db_obj.status = obj_in.status
        if obj_in.confidence is not None:
            db_obj.confidence = obj_in.confidence
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def update_requirement_fields(self, db: AsyncSession, db_obj: Requirement, *, title: str, description: str, requirement_type: str, priority: str, source: str, status: str, confidence: Optional[float]) -> Requirement:
        db_obj.title = title.strip()
        db_obj.description = description.strip()
        db_obj.requirement_type = requirement_type
        db_obj.priority = priority
        db_obj.source = source
        db_obj.status = status
        db_obj.confidence = confidence
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def get_generation_by_id(self, db: AsyncSession, gen_id: uuid.UUID, refresh: bool = False) -> RequirementGeneration | None:
        stmt = self._apply_refresh(select(RequirementGeneration).filter(RequirementGeneration.id == gen_id), refresh)
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_generations_for_project(self, db: AsyncSession, project_id: uuid.UUID) -> List[RequirementGeneration]:
        stmt = select(RequirementGeneration).filter(RequirementGeneration.project_id == project_id).order_by(RequirementGeneration.created_at.desc())
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def create_generation(self, db: AsyncSession, project_id: uuid.UUID, agent_type: str, agent_version: str, prompt_version: str, model_provider: str, model_name: str, input_payload: Dict[str, Any], created_by: Optional[uuid.UUID] = None) -> RequirementGeneration:
        db_obj = RequirementGeneration(project_id=project_id, agent_type=agent_type, agent_version=agent_version, prompt_version=prompt_version, model_provider=model_provider, model_name=model_name, input_payload=input_payload, status="RUNNING", created_by=created_by)
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def update_generation(self, db: AsyncSession, db_obj: RequirementGeneration, status: str, output_payload: Optional[Dict[str, Any]] = None, latency_ms: Optional[int] = None, input_tokens: Optional[int] = None, output_tokens: Optional[int] = None, total_tokens: Optional[int] = None, error_code: Optional[str] = None, error_message: Optional[str] = None) -> RequirementGeneration:
        db_obj.status = status
        db_obj.completed_at = datetime.now(timezone.utc)
        if output_payload is not None:
            db_obj.output_payload = output_payload
        if latency_ms is not None:
            db_obj.latency_ms = latency_ms
        if input_tokens is not None:
            db_obj.input_tokens = input_tokens
        if output_tokens is not None:
            db_obj.output_tokens = output_tokens
        if total_tokens is not None:
            db_obj.total_tokens = total_tokens
        if error_code is not None:
            db_obj.error_code = error_code
        if error_message is not None:
            db_obj.error_message = error_message
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def get_actor_by_name(self, db: AsyncSession, project_id: uuid.UUID, name: str) -> ProjectActor | None:
        stmt = select(ProjectActor).filter(and_(ProjectActor.project_id == project_id, ProjectActor.name == name))
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_actors_for_project(self, db: AsyncSession, project_id: uuid.UUID, refresh: bool = False) -> List[ProjectActor]:
        stmt = self._apply_refresh(select(ProjectActor).filter(ProjectActor.project_id == project_id), refresh)
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def create_actor(self, db: AsyncSession, project_id: uuid.UUID, name: str, description: str, actor_type: str, source: str) -> ProjectActor:
        db_obj = ProjectActor(project_id=project_id, name=name.strip(), description=description.strip(), actor_type=actor_type, source=source)
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def get_use_case_by_code(self, db: AsyncSession, project_id: uuid.UUID, code: str) -> UseCase | None:
        stmt = select(UseCase).filter(and_(UseCase.project_id == project_id, UseCase.use_case_code == code))
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_use_cases_for_project(self, db: AsyncSession, project_id: uuid.UUID, refresh: bool = False) -> List[UseCase]:
        stmt = select(UseCase).filter(UseCase.project_id == project_id).options(selectinload(UseCase.requirements))
        stmt = self._apply_refresh(stmt, refresh)
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def create_use_case(self, db: AsyncSession, project_id: uuid.UUID, actor_id: Optional[uuid.UUID], use_case_code: str, title: str, description: str, priority: str, source: str, requirements: List[Requirement] = []) -> UseCase:
        db_obj = UseCase(project_id=project_id, actor_id=actor_id, use_case_code=use_case_code.strip(), title=title.strip(), description=description.strip(), priority=priority, source=source, requirements=requirements)
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def get_user_story_by_code(self, db: AsyncSession, project_id: uuid.UUID, code: str) -> UserStory | None:
        stmt = select(UserStory).filter(and_(UserStory.project_id == project_id, UserStory.story_code == code))
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_user_stories_for_project(self, db: AsyncSession, project_id: uuid.UUID, refresh: bool = False) -> List[UserStory]:
        stmt = select(UserStory).filter(UserStory.project_id == project_id).options(selectinload(UserStory.acceptance_criteria))
        stmt = self._apply_refresh(stmt, refresh)
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def create_user_story(self, db: AsyncSession, project_id: uuid.UUID, requirement_id: Optional[uuid.UUID], story_code: str, title: str, story: str, priority: str, status: str = "DRAFT") -> UserStory:
        db_obj = UserStory(project_id=project_id, requirement_id=requirement_id, story_code=story_code.strip(), title=title.strip(), story=story.strip(), priority=priority, status=status)
        db.add(db_obj)
        await db.flush()
        return db_obj

    async def add_acceptance_criterion(self, db: AsyncSession, user_story_id: uuid.UUID, criterion: str, order_index: int) -> AcceptanceCriterion:
        db_obj = AcceptanceCriterion(user_story_id=user_story_id, criterion=criterion.strip(), order_index=order_index)
        db.add(db_obj)
        await db.flush()
        return db_obj

requirement_repository = RequirementRepository()
