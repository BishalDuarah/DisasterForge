import logging
import uuid
import time
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.repositories.requirement import requirement_repository
from app.repositories.project import project_repository
from ai_engine.providers.base import LLMProvider
from ai_engine.providers.gemini import GeminiProvider
from ai_engine.providers.mock import MockProvider
from ai_engine.agents.agents import RequirementAnalystAgent, RequirementAnalystInput
from app.models.requirement import Requirement
from app.schemas.requirement import RequirementCreate, RequirementUpdate

logger = logging.getLogger(__name__)


def get_llm_provider() -> LLMProvider:
    if settings.LLM_PROVIDER == "mock":
        return MockProvider()
    elif settings.LLM_PROVIDER == "gemini":
        return GeminiProvider(
            api_key=settings.LLM_API_KEY,
            model=settings.LLM_MODEL,
            timeout_seconds=60.0
        )
    else:
        raise ValueError(f"Unsupported LLM provider: {settings.LLM_PROVIDER}")


class RequirementService:
    async def analyze_requirements(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        user_request: str,
        user_id: uuid.UUID
    ) -> Dict[str, Any]:
        project = await project_repository.get_by_id(db, project_id)
        if not project:
            raise ValueError("Project not found.")

        baseline_state = await requirement_repository.get_project_requirement_state(db, project_id, refresh=True)
        baseline = self._build_baseline(baseline_state)
        input_payload = {
            "project_name": project.name,
            "project_description": project.description or "",
            "disaster_type": project.disaster_type,
            "user_request": user_request,
            "_reconciliation_baseline": {
                "captured_at": datetime.now(timezone.utc).isoformat(),
                **baseline,
            },
        }

        provider = get_llm_provider()
        agent = RequirementAnalystAgent(provider)

        gen_record = await requirement_repository.create_generation(
            db=db,
            project_id=project_id,
            agent_type=agent.identity.name,
            agent_version=agent.agent_version,
            prompt_version=agent.prompt_version,
            model_provider=settings.LLM_PROVIDER,
            model_name=settings.LLM_MODEL,
            input_payload=input_payload,
            created_by=user_id
        )
        await db.commit()
        gen_id = gen_record.id

        start_time = time.time()
        try:
            agent_input = RequirementAnalystInput(
                project_name=project.name,
                project_description=project.description or "",
                disaster_type=project.disaster_type,
                user_request=user_request
            )
            result = await agent.execute(agent_input)
            latency_ms = int((time.time() - start_time) * 1000)
            metadata = result.__dict__.get("_metadata", {})
            result_dict = result.model_dump()

            reconciliation = await self._persist_generation_success(
                db=db,
                project_id=project_id,
                gen_id=gen_id,
                result_dict=result_dict,
                latency_ms=latency_ms,
                metadata=metadata,
                created_by=user_id,
                baseline=baseline,
            )
            return {
                "generation_id": str(gen_id),
                "status": "GENERATED",
                "agent_type": agent.identity.name,
                "agent_version": agent.agent_version,
                "prompt_version": agent.prompt_version,
                "model_provider": settings.LLM_PROVIDER,
                "model_name": settings.LLM_MODEL,
                "latency_ms": latency_ms,
                "analysis": result_dict,
                "reconciliation_summary": reconciliation,
            }

        except Exception as exc:
            latency_ms = int((time.time() - start_time) * 1000)
            try:
                await db.rollback()
            except Exception:
                pass
            try:
                await self._persist_generation_failure(db=db, gen_id=gen_id, exc=exc, latency_ms=latency_ms)
            except Exception:
                logger.exception("Failed to persist requirement generation failure audit")
            raise

    def _norm(self, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, list):
            return [self._norm(v) for v in value]
        if isinstance(value, dict):
            return {k: self._norm(v) for k, v in value.items()}
        return value

    def _conflict(self, summary: Dict[str, Any], artifact_type: str, key: str, reason: str, resolution: str, existing_status: Optional[str] = None, existing_source: Optional[str] = None) -> None:
        item = {"artifact_type": artifact_type, "key": key, "reason": reason, "resolution": resolution}
        if existing_status is not None:
            item["existing_status"] = existing_status
        if existing_source is not None:
            item["existing_source"] = existing_source
        summary["conflicts"].append(item)

    def _build_baseline(self, states: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {
            "requirement_count": len(states),
            "state_fingerprint": requirement_repository.state_fingerprint(states),
            "schema_version": 1,
        }

    def _is_stale(self, baseline: Dict[str, Any], current_rows: List[Requirement]) -> bool:
        current_states = [requirement_repository._requirement_state(r) for r in current_rows]
        if baseline.get("requirement_count") != len(current_states):
            return True
        return baseline.get("state_fingerprint") != requirement_repository.state_fingerprint(current_states)

    def _validate_unique(self, items: List[Dict[str, Any]], field: str) -> None:
        seen: set[str] = set()
        for item in items:
            value = self._norm(item.get(field, ""))
            if not value:
                raise ValueError(f"Invalid AI output: {field} is required.")
            if value in seen:
                raise ValueError(f"Duplicate {field} '{value}' in AI output.")
            seen.add(value)

    def _validate_ai_output(self, result_dict: Dict[str, Any]) -> None:
        requirement_items: List[Dict[str, Any]] = []
        for key in ("functional_requirements", "non_functional_requirements", "constraints"):
            requirement_items.extend(result_dict.get(key) or [])
        self._validate_unique(requirement_items, "requirement_code")
        self._validate_unique(result_dict.get("actors") or [], "name")
        self._validate_unique(result_dict.get("use_cases") or [], "use_case_code")
        self._validate_unique(result_dict.get("user_stories") or [], "story_code")


    async def _persist_generation_success(self, db: AsyncSession, project_id: uuid.UUID, gen_id: uuid.UUID, result_dict: Dict[str, Any], latency_ms: int, metadata: Dict[str, Any], created_by: uuid.UUID, baseline: Dict[str, Any]) -> Dict[str, Any]:
        summary = {"created": [], "updated": [], "unchanged": [], "protected": [], "retained_omitted": [], "conflicts": []}
        try:
            locked = await requirement_repository.lock_project(db, project_id)
            if locked is None:
                raise ValueError("Project not found.")
            gen_record = await requirement_repository.get_generation_by_id(db, gen_id, refresh=True)
            if not gen_record:
                raise ValueError("Generation record not found.")
            if gen_record.status == "GENERATED":
                return summary

            self._validate_ai_output(result_dict)

            existing_requirements = await requirement_repository.list_for_project(db, project_id, refresh=True)
            if self._is_stale(baseline, existing_requirements):
                raise ValueError("Stale generation result: requirement state changed after analysis started.")

            req_by_code = {r.requirement_code: r for r in existing_requirements}
            seen_codes: set[str] = set()
            conflicted_requirement_codes: set[str] = set()
            incoming_reqs: List[Dict[str, Any]] = []
            for key in ("functional_requirements", "non_functional_requirements", "constraints"):
                for item in result_dict.get(key) or []:
                    incoming_reqs.append(item)

            for req in incoming_reqs:
                code = self._norm(req.get("requirement_code", ""))
                seen_codes.add(code)
                proposed = {"requirement_code": code, "title": self._norm(req.get("title", "")), "description": self._norm(req.get("description", "")), "requirement_type": req.get("requirement_type"), "priority": req.get("priority")}
                existing = req_by_code.get(code)
                if existing is None:
                    await requirement_repository.create(db=db, project_id=project_id, obj_in=RequirementCreate(requirement_code=proposed["requirement_code"], title=proposed["title"], description=proposed["description"], requirement_type=proposed["requirement_type"], priority=proposed["priority"], source="AI_GENERATED", status="DRAFT", confidence=0.85), created_by=created_by)
                    summary["created"].append({"artifact_type": "requirement", "key": code})
                    continue

                existing_state = {"title": existing.title, "description": existing.description, "requirement_type": existing.requirement_type, "priority": existing.priority}
                proposed_state = {k: proposed[k] for k in existing_state.keys()}
                is_same = existing_state == proposed_state
                eligible = (
                    existing.status == "DRAFT"
                    and existing.source == "AI_GENERATED"
                    and not await requirement_repository.has_dependent_references(db, existing.id)
                )
                if not eligible:
                    summary["protected"].append({"artifact_type": "requirement", "key": code, "status": existing.status, "source": existing.source})
                    if not is_same:
                        conflicted_requirement_codes.add(code)
                        self._conflict(summary, "requirement", code, "protected_requirement_conflicts_with_ai_output", "preserved_existing", existing.status, existing.source)
                    else:
                        summary["unchanged"].append({"artifact_type": "requirement", "key": code})
                    continue

                if is_same:
                    summary["unchanged"].append({"artifact_type": "requirement", "key": code})
                else:
                    await requirement_repository.update_requirement_fields(db, existing, title=proposed["title"], description=proposed["description"], requirement_type=proposed["requirement_type"], priority=proposed["priority"], source="AI_GENERATED", status="DRAFT", confidence=0.85)
                    summary["updated"].append({"artifact_type": "requirement", "key": code})

            for code, existing in req_by_code.items():
                if code not in seen_codes:
                    summary["retained_omitted"].append({"artifact_type": "requirement", "key": code, "status": existing.status, "source": existing.source})


            current_requirements = await requirement_repository.list_for_project(db, project_id, refresh=True)
            req_by_code = {r.requirement_code: r for r in current_requirements}

            conflicted_actor_names: set[str] = set()
            actor_by_name = {a.name: a for a in await requirement_repository.list_actors_for_project(db, project_id, refresh=True)}
            seen_actors: set[str] = set()
            for act in result_dict.get("actors") or []:
                name = self._norm(act.get("name", ""))
                seen_actors.add(name)
                proposed = {"name": name, "description": self._norm(act.get("description", "")), "actor_type": act.get("actor_type")}
                existing = actor_by_name.get(name)
                if existing is None:
                    created = await requirement_repository.create_actor(db=db, project_id=project_id, name=proposed["name"], description=proposed["description"], actor_type=proposed["actor_type"], source="AI_GENERATED")
                    actor_by_name[name] = created
                    summary["created"].append({"artifact_type": "actor", "key": name})
                else:
                    same = existing.description == proposed["description"] and existing.actor_type == proposed["actor_type"]
                    if same:
                        summary["unchanged"].append({"artifact_type": "actor", "key": name})
                    else:
                        conflicted_actor_names.add(name)
                        summary["protected"].append({"artifact_type": "actor", "key": name, "source": existing.source})
                        self._conflict(summary, "actor", name, "existing_actor_conflicts_with_ai_output", "preserved_existing", existing_source=existing.source)
            for name, existing in actor_by_name.items():
                if name not in seen_actors:
                    summary["retained_omitted"].append({"artifact_type": "actor", "key": name, "source": existing.source})

            uc_by_code = {uc.use_case_code: uc for uc in await requirement_repository.list_use_cases_for_project(db, project_id, refresh=True)}
            seen_ucs: set[str] = set()
            for uc in result_dict.get("use_cases") or []:
                code = self._norm(uc.get("use_case_code", ""))
                seen_ucs.add(code)
                actor_name = self._norm(uc.get("actor_name", ""))
                actor_id = None
                if actor_name:
                    if actor_name not in actor_by_name:
                        self._conflict(summary, "use_case", f"{code}:{actor_name}", f"missing_actor:{actor_name}", "actor_reference_skipped")
                    elif actor_name in conflicted_actor_names:
                        self._conflict(summary, "use_case", f"{code}:{actor_name}", f"conflicting_actor:{actor_name}", "actor_reference_skipped")
                    else:
                        actor_id = actor_by_name[actor_name].id
                proposed = {"use_case_code": code, "title": self._norm(uc.get("title", "")), "description": self._norm(uc.get("description", "")), "priority": uc.get("priority"), "actor_id": actor_id}
                related_reqs: List[Requirement] = []
                seen_related: set[str] = set()
                for rc in uc.get("related_requirement_codes") or []:
                    rc = self._norm(rc)
                    if rc in seen_related:
                        continue
                    seen_related.add(rc)
                    r = req_by_code.get(rc)
                    if r is None:
                        self._conflict(summary, "use_case", f"{code}:{rc}", f"missing_related_requirement:{rc}", "relationship_skipped")
                    elif rc in conflicted_requirement_codes:
                        self._conflict(summary, "use_case", f"{code}:{rc}", f"conflicting_requirement:{rc}", "relationship_skipped")
                    else:
                        related_reqs.append(r)
                existing = uc_by_code.get(code)
                if existing is None:
                    await requirement_repository.create_use_case(db=db, project_id=project_id, actor_id=actor_id, use_case_code=code, title=proposed["title"], description=proposed["description"], priority=proposed["priority"], source="AI_GENERATED", requirements=related_reqs)
                    summary["created"].append({"artifact_type": "use_case", "key": code})
                else:
                    existing_req_codes = sorted([r.requirement_code for r in existing.requirements])
                    proposed_req_codes = sorted([r.requirement_code for r in related_reqs])
                    same = (existing.title == proposed["title"] and existing.description == proposed["description"] and existing.priority == proposed["priority"] and (existing.actor_id == actor_id) and existing_req_codes == proposed_req_codes)
                    if same:
                        summary["unchanged"].append({"artifact_type": "use_case", "key": code})
                    else:
                        metadata_conflict = (existing.title != proposed["title"] or existing.description != proposed["description"] or existing.priority != proposed["priority"] or existing.actor_id != actor_id)
                        if metadata_conflict:
                            for r in related_reqs:
                                if r.requirement_code not in existing_req_codes:
                                    self._conflict(summary, "use_case", f"{code}:{r.requirement_code}", "use_case_metadata_conflict_blocks_relationship", "relationship_skipped")
                            if actor_id is not None and existing.actor_id != actor_id:
                                self._conflict(summary, "use_case", f"{code}:actor", "use_case_metadata_conflict_preserves_actor", "actor_reference_preserved")
                            summary["protected"].append({"artifact_type": "use_case", "key": code, "source": existing.source})
                            self._conflict(summary, "use_case", code, "existing_use_case_conflicts_with_ai_output", "preserved_existing_metadata_and_relationships")
                        else:
                            existing_ids = {r.id for r in existing.requirements}
                            added = False
                            for r in related_reqs:
                                if r.id not in existing_ids:
                                    existing.requirements.append(r)
                                    added = True
                            if added:
                                db.add(existing)
                                await db.flush()
                                summary["updated"].append({"artifact_type": "use_case", "key": code, "change": "added_missing_relationships_only"})
                            else:
                                summary["unchanged"].append({"artifact_type": "use_case", "key": code})
            for code, existing in uc_by_code.items():
                if code not in seen_ucs:
                    summary["retained_omitted"].append({"artifact_type": "use_case", "key": code, "source": existing.source})

            story_by_code = {s.story_code: s for s in await requirement_repository.list_user_stories_for_project(db, project_id, refresh=True)}
            seen_stories: set[str] = set()
            for us in result_dict.get("user_stories") or []:
                code = self._norm(us.get("story_code", ""))
                seen_stories.add(code)
                req_code = self._norm(us.get("related_requirement_code") or "")
                req_id = None
                if req_code:
                    if req_code not in req_by_code:
                        self._conflict(summary, "user_story", f"{code}:{req_code}", f"missing_related_requirement:{req_code}", "relationship_skipped")
                    elif req_code in conflicted_requirement_codes:
                        self._conflict(summary, "user_story", f"{code}:{req_code}", f"conflicting_requirement:{req_code}", "relationship_skipped")
                    else:
                        req_id = req_by_code[req_code].id
                proposed = {"title": self._norm(us.get("title", "")), "story": self._norm(us.get("story", "")), "priority": us.get("priority"), "requirement_id": req_id}
                criteria = [self._norm(c) for c in (us.get("acceptance_criteria") or [])]
                existing = story_by_code.get(code)
                if existing is None:
                    db_story = await requirement_repository.create_user_story(db=db, project_id=project_id, requirement_id=req_id, story_code=code, title=proposed["title"], story=proposed["story"], priority=proposed["priority"], status="DRAFT")
                    for index, criterion in enumerate(criteria):
                        await requirement_repository.add_acceptance_criterion(db=db, user_story_id=db_story.id, criterion=criterion, order_index=index)
                    summary["created"].append({"artifact_type": "user_story", "key": code})
                else:
                    existing_criteria = sorted([c.criterion for c in (existing.acceptance_criteria or [])])
                    proposed_criteria = sorted(criteria)
                    same = (existing.title == proposed["title"] and existing.story == proposed["story"] and existing.priority == proposed["priority"] and existing.requirement_id == proposed["requirement_id"] and existing_criteria == proposed_criteria)
                    if same:
                        summary["unchanged"].append({"artifact_type": "user_story", "key": code})
                    else:
                        summary["protected"].append({"artifact_type": "user_story", "key": code, "status": existing.status})
                        self._conflict(summary, "user_story", code, "existing_user_story_conflicts_with_ai_output", "preserved_existing")
            for code, existing in story_by_code.items():
                if code not in seen_stories:
                    summary["retained_omitted"].append({"artifact_type": "user_story", "key": code, "status": existing.status})

            output_payload = dict(result_dict)
            output_payload["reconciliation_summary"] = summary
            await requirement_repository.update_generation(db=db, db_obj=gen_record, status="GENERATED", output_payload=output_payload, latency_ms=latency_ms, input_tokens=metadata.get("input_tokens"), output_tokens=metadata.get("output_tokens"), total_tokens=metadata.get("total_tokens"))
            await db.commit()
            return summary
        except Exception:
            await db.rollback()
            raise


    async def _persist_generation_failure(self, db: AsyncSession, gen_id: uuid.UUID, exc: Exception, latency_ms: int) -> None:
        try:
            gen_record = await requirement_repository.get_generation_by_id(db, gen_id, refresh=True)
            if not gen_record:
                return
            if gen_record.status in ("GENERATED", "FAILED"):
                return
            await requirement_repository.update_generation(db=db, db_obj=gen_record, status="FAILED", latency_ms=latency_ms, error_code=exc.__class__.__name__, error_message=str(exc)[:900])
            await db.commit()
        except Exception:
            try:
                await db.rollback()
            except Exception:
                pass
            logger.exception("Failed to persist requirement generation failure audit")


    async def create_manual_requirement(self, db: AsyncSession, project_id: uuid.UUID, obj_in: RequirementCreate, user_id: uuid.UUID) -> Requirement:
        try:
            locked = await requirement_repository.lock_project(db, project_id)
            if locked is None:
                raise ValueError("Project not found.")
            existing = await requirement_repository.get_by_code(db, project_id, obj_in.requirement_code, refresh=True)
            if existing:
                raise ValueError(f"Requirement with code {obj_in.requirement_code} already exists.")
            obj_in.source = "HUMAN_CREATED"
            obj_in.confidence = None
            req = await requirement_repository.create(db, project_id, obj_in, user_id)
            await db.commit()
            await db.refresh(req)
            return req
        except Exception:
            await db.rollback()
            raise

    async def update_requirement(self, db: AsyncSession, project_id: uuid.UUID, req_id: uuid.UUID, obj_in: RequirementUpdate) -> Requirement:
        try:
            locked = await requirement_repository.lock_project(db, project_id)
            if locked is None:
                raise ValueError("Project not found.")
            req = await requirement_repository.get_by_id(db, req_id, refresh=True)
            if not req or req.project_id != project_id:
                raise ValueError("Requirement not found.")
            is_material_change = False
            if obj_in.title is not None and obj_in.title.strip() != req.title:
                is_material_change = True
            if obj_in.description is not None and obj_in.description.strip() != req.description:
                is_material_change = True
            if obj_in.requirement_type is not None and obj_in.requirement_type != req.requirement_type:
                is_material_change = True
            if obj_in.priority is not None and obj_in.priority != req.priority:
                is_material_change = True
            updated_req = await requirement_repository.update(db, req, obj_in)
            if is_material_change:
                if req.source in ("AI_GENERATED", "AI_REFINED"):
                    updated_req.source = "AI_REFINED"
                elif req.source in ("HUMAN_CREATED", "HUMAN_REFINED"):
                    updated_req.source = "HUMAN_REFINED"
            await db.commit()
            await db.refresh(updated_req)
            return updated_req
        except Exception:
            await db.rollback()
            raise

    async def approve_requirement(self, db: AsyncSession, project_id: uuid.UUID, req_id: uuid.UUID, user_id: uuid.UUID) -> Requirement:
        try:
            locked = await requirement_repository.lock_project(db, project_id)
            if locked is None:
                raise ValueError("Project not found.")
            req = await requirement_repository.get_by_id(db, req_id, refresh=True)
            if not req or req.project_id != project_id:
                raise ValueError("Requirement not found.")
            req.status = "APPROVED"
            req.approved_by = user_id
            req.approved_at = datetime.now(timezone.utc)
            await db.commit()
            await db.refresh(req)
            return req
        except Exception:
            await db.rollback()
            raise

    async def reject_requirement(self, db: AsyncSession, project_id: uuid.UUID, req_id: uuid.UUID) -> Requirement:
        try:
            locked = await requirement_repository.lock_project(db, project_id)
            if locked is None:
                raise ValueError("Project not found.")
            req = await requirement_repository.get_by_id(db, req_id, refresh=True)
            if not req or req.project_id != project_id:
                raise ValueError("Requirement not found.")
            req.status = "REJECTED"
            await db.commit()
            await db.refresh(req)
            return req
        except Exception:
            await db.rollback()
            raise

requirement_service = RequirementService()
