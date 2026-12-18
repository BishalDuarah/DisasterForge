import uuid
import time
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from app.core.config import settings
from app.repositories.architecture import ArchitectureRepository
from app.repositories.requirement import RequirementRepository
from app.models.architecture import (
    Architecture,
    ArchitectureComponent,
    ComponentRelationship,
    ArchitectureDataEntity,
    ArchitectureApi,
    ArchitectureDecision,
    ArchitectureGeneration
)
from app.models.requirement import Requirement
from app.models.project import Project
from ai_engine.providers.gemini import GeminiProvider
from ai_engine.providers.mock import MockProvider
from ai_engine.agents.agents import ArchitectureAnalystAgent, ArchitectureAnalystInput

class ArchitectureService:
    def __init__(self):
        self.repo = ArchitectureRepository()
        self.req_repo = RequirementRepository()

    def _get_provider(self) -> Any:
        if settings.LLM_PROVIDER == "gemini":
            return GeminiProvider(
                api_key=settings.LLM_API_KEY,
                model=settings.LLM_MODEL
            )
        else:
            return MockProvider()

    async def analyze_architecture(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        user_request: str,
        user_id: uuid.UUID
    ) -> Dict[str, Any]:
        # 1. Retrieve project and check permissions
        project = await db.get(Project, project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")

        # 2. Retrieve approved requirements (Authoritative source of truth)
        approved_reqs = await self.req_repo.list_for_project(
            db=db,
            project_id=project_id,
            status_filter="APPROVED"
        )
        if not approved_reqs:
            raise HTTPException(
                status_code=400,
                detail="Architecture generation requires at least one approved requirement."
            )

        # Retrieve extra context mapping metadata (actors, use cases, stories)
        actors = await self.req_repo.list_actors_for_project(db, project_id)
        use_cases = await self.req_repo.list_use_cases_for_project(db, project_id)
        stories = await self.req_repo.list_user_stories_for_project(db, project_id)

        # 3. Create approved requirement snapshot
        req_snapshot = []
        for req in approved_reqs:
            req_snapshot.append({
                "id": str(req.id),
                "requirement_code": req.requirement_code,
                "title": req.title,
                "description": req.description,
                "requirement_type": req.requirement_type,
                "priority": req.priority
            })

        input_payload = {
            "user_request": user_request,
            "project_name": project.name,
            "project_description": project.description or "",
            "disaster_type": project.disaster_type
        }

        # 4. Transaction 1: Create generation record (status = RUNNING) and COMMIT
        provider = self._get_provider()
        agent = ArchitectureAnalystAgent(provider)

        gen_record = await self.repo.create_generation(
            db=db,
            project_id=project_id,
            agent_type=agent.identity.name,
            agent_version=agent.agent_version,
            prompt_version=agent.prompt_version,
            input_payload=input_payload,
            approved_requirement_snapshot=req_snapshot,
            model_provider=settings.LLM_PROVIDER,
            model_name=settings.LLM_MODEL,
            created_by=user_id
        )
        await db.commit()
        gen_id = gen_record.id

        # 5. Call LLM (outside database transaction to prevent locking pools)
        start_time = time.time()
        try:
            # Map database context into analyst input
            actors_list = [{"id": str(a.id), "name": a.name, "actor_type": a.actor_type} for a in actors]
            uc_list = [{"id": str(uc.id), "use_case_code": uc.use_case_code, "title": uc.title} for uc in use_cases]
            us_list = [{"id": str(us.id), "story_code": us.story_code, "story": us.story} for us in stories]

            agent_input = ArchitectureAnalystInput(
                project_name=project.name,
                project_description=project.description or "",
                disaster_type=project.disaster_type,
                approved_requirements=req_snapshot,
                actors=actors_list,
                use_cases=uc_list,
                user_stories=us_list,
                user_request=user_request
            )

            result = await agent.execute(agent_input)
            latency_ms = int((time.time() - start_time) * 1000)

            # Metadata extraction
            metadata = result.__dict__.get("_metadata", {})
            result_dict = result.model_dump()

            # 6. Transaction 2: Persist successful architecture elements
            await self._persist_architecture_success(
                db=db,
                project_id=project_id,
                gen_id=gen_id,
                result_dict=result_dict,
                latency_ms=latency_ms,
                metadata=metadata,
                approved_reqs=approved_reqs,
                created_by=user_id
            )

            # Load the finalized architecture
            gen_obj = await self.repo.get_generation(db, project_id, gen_id)
            return {
                "generation_id": str(gen_id),
                "status": "GENERATED",
                "architecture_id": str(gen_obj.architecture_id) if gen_obj else None,
                "result": result_dict
            }

        except Exception as exc:
            # Rollback active transaction if in error
            await db.rollback()
            latency_ms = int((time.time() - start_time) * 1000)

            # Persist failure details inside isolated Transaction
            await self._persist_architecture_failure(
                db=db,
                gen_id=gen_id,
                exc=exc,
                latency_ms=latency_ms
            )

            if isinstance(exc, HTTPException):
                raise exc
            raise HTTPException(status_code=502, detail=f"Architecture analysis failed: {str(exc)}")

    async def refine_architecture(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        base_architecture_id: uuid.UUID,
        refinement_instruction: str,
        user_id: uuid.UUID
    ) -> Dict[str, Any]:
        # 1. Retrieve project and check permissions
        project = await db.get(Project, project_id)
        if not project:
            raise HTTPException(status_code=404, detail="Project not found.")

        # 2. Retrieve base architecture (project-scoped) and gate lifecycle
        base_arch = await self.repo.get_by_id(db, project_id, base_architecture_id)
        if not base_arch:
            raise HTTPException(status_code=404, detail="Base architecture not found in this project.")

        if base_arch.status == "APPROVED":
            raise HTTPException(status_code=409, detail="Approved architectures are immutable and cannot be refined. Generate a new architecture instead.")
        if base_arch.status == "REJECTED":
            raise HTTPException(status_code=409, detail="Rejected architectures are immutable and cannot be refined.")
        if base_arch.status != "DRAFT":
            raise HTTPException(status_code=409, detail="Only DRAFT architectures can be refined.")

        # 3. Retrieve approved requirements (Authoritative source of truth)
        approved_reqs = await self.req_repo.list_for_project(
            db=db,
            project_id=project_id,
            status_filter="APPROVED"
        )
        if not approved_reqs:
            raise HTTPException(
                status_code=400,
                detail="Architecture refinement requires at least one approved requirement."
            )

        actors = await self.req_repo.list_actors_for_project(db, project_id)
        use_cases = await self.req_repo.list_use_cases_for_project(db, project_id)
        stories = await self.req_repo.list_user_stories_for_project(db, project_id)

        req_snapshot = []
        for req in approved_reqs:
            req_snapshot.append({
                "id": str(req.id),
                "requirement_code": req.requirement_code,
                "title": req.title,
                "description": req.description,
                "requirement_type": req.requirement_type,
                "priority": req.priority
            })

        # 4. Build source architecture snapshot (agent/mock-consumable shape) and lineage payload
        source_snapshot = self._build_source_architecture_snapshot(base_arch)

        input_payload = {
            "operation": "REFINE",
            "base_architecture_id": str(base_arch.id),
            "refinement_instruction": refinement_instruction,
            "source_architecture_snapshot": source_snapshot
        }
        parent_generation_id = await self.repo.get_generation_id_for_architecture(
            db, project_id, base_arch.id
        )
        if parent_generation_id:
            input_payload["parent_generation_id"] = str(parent_generation_id)

        # 5. Transaction 1: Create generation record (status = RUNNING) and COMMIT
        provider = self._get_provider()
        agent = ArchitectureAnalystAgent(provider)

        gen_record = await self.repo.create_generation(
            db=db,
            project_id=project_id,
            agent_type=agent.identity.name,
            agent_version=agent.agent_version,
            prompt_version=agent.prompt_version,
            input_payload=input_payload,
            approved_requirement_snapshot=req_snapshot,
            model_provider=settings.LLM_PROVIDER,
            model_name=settings.LLM_MODEL,
            created_by=user_id
        )
        await db.commit()
        gen_id = gen_record.id

        # 6. Call LLM (outside database transaction to prevent locking pools)
        start_time = time.time()
        try:
            actors_list = [{"id": str(a.id), "name": a.name, "actor_type": a.actor_type} for a in actors]
            uc_list = [{"id": str(uc.id), "use_case_code": uc.use_case_code, "title": uc.title} for uc in use_cases]
            us_list = [{"id": str(us.id), "story_code": us.story_code, "story": us.story} for us in stories]

            agent_input = ArchitectureAnalystInput(
                project_name=project.name,
                project_description=project.description or "",
                disaster_type=project.disaster_type,
                approved_requirements=req_snapshot,
                actors=actors_list,
                use_cases=uc_list,
                user_stories=us_list,
                user_request=refinement_instruction,
                source_architecture=source_snapshot,
                refinement_instruction=refinement_instruction
            )

            result = await agent.execute(agent_input)
            latency_ms = int((time.time() - start_time) * 1000)

            metadata = result.__dict__.get("_metadata", {})
            result_dict = result.model_dump()

            # 7. Transaction 2: Persist the refined architecture as a new DRAFT version
            await self._persist_architecture_success(
                db=db,
                project_id=project_id,
                gen_id=gen_id,
                result_dict=result_dict,
                latency_ms=latency_ms,
                metadata=metadata,
                approved_reqs=approved_reqs,
                created_by=user_id,
                architecture_source="AI_REFINED",
                artifact_source="AI_REFINED"
            )

            # Load the finalized architecture and its coverage metric
            gen_obj = await self.repo.get_generation(db, project_id, gen_id)
            arch_obj = None
            if gen_obj and gen_obj.architecture_id:
                arch_obj = await self.repo.get_by_id(db, project_id, gen_obj.architecture_id)
            coverage = 0.0
            if arch_obj:
                coverage = await self.calculate_mapping_coverage(db, project_id, arch_obj.id)

            return {
                "generation_id": str(gen_id),
                "status": "GENERATED",
                "architecture_id": str(arch_obj.id) if arch_obj else None,
                "version": arch_obj.version if arch_obj else None,
                "architecture_status": arch_obj.status if arch_obj else "DRAFT",
                "source": arch_obj.source if arch_obj else "AI_REFINED",
                "coverage_percentage": coverage,
                "result": result_dict
            }

        except Exception as exc:
            await db.rollback()
            latency_ms = int((time.time() - start_time) * 1000)

            await self._persist_architecture_failure(
                db=db,
                gen_id=gen_id,
                exc=exc,
                latency_ms=latency_ms
            )

            if isinstance(exc, HTTPException):
                raise exc
            raise HTTPException(status_code=502, detail=f"Architecture refinement failed: {str(exc)}")

    @staticmethod
    def _build_source_architecture_snapshot(arch: Architecture) -> Dict[str, Any]:
        """Proposal-shaped snapshot of the base architecture for agent + mock consumption."""
        comp_code_by_id = {c.id: c.component_code for c in arch.components}

        components = [
            {
                "component_code": c.component_code,
                "name": c.name,
                "component_type": c.component_type,
                "description": c.description,
                "responsibilities": c.responsibilities,
                "technology": c.technology,
                "source": c.source
            }
            for c in arch.components
        ]

        relationships = [
            {
                "source_component_code": comp_code_by_id.get(r.source_component_id),
                "target_component_code": comp_code_by_id.get(r.target_component_id),
                "relationship_type": r.relationship_type,
                "description": r.description
            }
            for r in arch.component_relationships
        ]

        data_entities = [
            {
                "entity_code": e.entity_code,
                "name": e.name,
                "description": e.description,
                "attributes": e.attributes,
                "source": e.source
            }
            for e in arch.data_entities
        ]

        apis = [
            {
                "api_code": a.api_code,
                "name": a.name,
                "method": a.method,
                "path": a.path,
                "description": a.description,
                "request_schema": a.request_schema,
                "response_schema": a.response_schema,
                "authentication_required": a.authentication_required,
                "source": a.source
            }
            for a in arch.apis
        ]

        decisions = [
            {
                "decision_code": d.decision_code,
                "title": d.title,
                "context": d.context,
                "decision": d.decision,
                "rationale": d.rationale,
                "alternatives": d.alternatives,
                "consequences": d.consequences,
                "source": d.source
            }
            for d in arch.decisions
        ]

        requirement_mappings = []
        for c in arch.components:
            for r in c.requirements:
                requirement_mappings.append({"artifact_code": c.component_code, "requirement_code": r.requirement_code})
        for e in arch.data_entities:
            for r in e.requirements:
                requirement_mappings.append({"artifact_code": e.entity_code, "requirement_code": r.requirement_code})
        for a in arch.apis:
            for r in a.requirements:
                requirement_mappings.append({"artifact_code": a.api_code, "requirement_code": r.requirement_code})
        for d in arch.decisions:
            for r in d.requirements:
                requirement_mappings.append({"artifact_code": d.decision_code, "requirement_code": r.requirement_code})

        return {
            "architecture_id": str(arch.id),
            "version": arch.version,
            "title": arch.title,
            "description": arch.description,
            "architecture_style": arch.architecture_style,
            "status": arch.status,
            "source": arch.source,
            "components": components,
            "component_relationships": relationships,
            "data_entities": data_entities,
            "apis": apis,
            "architecture_decisions": decisions,
            "requirement_mappings": requirement_mappings
        }

    async def _persist_architecture_success(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        gen_id: uuid.UUID,
        result_dict: Dict[str, Any],
        latency_ms: int,
        metadata: Dict[str, Any],
        approved_reqs: List[Requirement],
        created_by: uuid.UUID,
        architecture_source: str = "AI_GENERATED",
        artifact_source: str = "AI_GENERATED"
    ):
        # 1. Fetch fresh DB references inside Transaction 2
        gen_record = await db.get(ArchitectureGeneration, gen_id)
        if not gen_record:
            raise ValueError("Generation record lost.")

        # 2. Business validation: Map code strings to DB requirements
        req_by_code = {r.requirement_code: r for r in approved_reqs}

        # Verify mapping requirements exist and are approved
        for mapping in result_dict.get("requirement_mappings", []):
            req_code = mapping["requirement_code"]
            if req_code not in req_by_code:
                raise HTTPException(
                    status_code=400,
                    detail=f"Proposed mapping references requirement '{req_code}' which is not approved in this project."
                )

        # 3. Determine version: project-scoped incremental versioning
        max_version = await self.repo.get_max_version(db, project_id)
        next_version = max_version + 1

        # 4. Create the core Architecture record
        title = f"Architecture Draft v{next_version}"
        description = result_dict.get("architecture_summary", "AI-assisted system architecture proposal.")

        arch = Architecture(
            project_id=project_id,
            version=next_version,
            title=title,
            description=description,
            architecture_style=result_dict.get("architecture_style", "OTHER"),
            status="DRAFT",
            source=architecture_source,
            created_by=created_by
        )
        db.add(arch)
        await db.flush() # Stamps arch.id

        # 4.5 Group requirement mappings beforehand to avoid post-flush lazy loading errors
        art_reqs = {}
        for mapping in result_dict.get("requirement_mappings", []):
            art_code = mapping["artifact_code"]
            req_code = mapping["requirement_code"]
            req_obj = req_by_code[req_code]
            if art_code not in art_reqs:
                art_reqs[art_code] = []
            art_reqs[art_code].append(req_obj)

        # 5. Create Components
        components_map = {}
        for comp_data in result_dict.get("components", []):
            comp = ArchitectureComponent(
                architecture_id=arch.id,
                component_code=comp_data["component_code"],
                name=comp_data["name"],
                component_type=comp_data["component_type"],
                description=comp_data["description"],
                responsibilities=comp_data["responsibilities"],
                technology=comp_data["technology"],
                source=artifact_source,
                requirements=art_reqs.get(comp_data["component_code"], [])
            )
            db.add(comp)
            components_map[comp_data["component_code"]] = comp

        # Flush to stamp component UUIDs for relationship mappings
        await db.flush()

        # 6. Create Relationships
        for rel_data in result_dict.get("component_relationships", []):
            src_code = rel_data["source_component_code"]
            tgt_code = rel_data["target_component_code"]

            if src_code not in components_map or tgt_code not in components_map:
                raise HTTPException(
                    status_code=400,
                    detail=f"Relationship references missing component code: {src_code} -> {tgt_code}"
                )

            rel = ComponentRelationship(
                architecture_id=arch.id,
                source_component_id=components_map[src_code].id,
                target_component_id=components_map[tgt_code].id,
                relationship_type=rel_data["relationship_type"],
                description=rel_data["description"]
            )
            db.add(rel)

        # 7. Create Data Entities
        entities_map = {}
        for ent_data in result_dict.get("data_entities", []):
            ent = ArchitectureDataEntity(
                architecture_id=arch.id,
                entity_code=ent_data["entity_code"],
                name=ent_data["name"],
                description=ent_data["description"],
                attributes=ent_data["attributes"],
                source=artifact_source,
                requirements=art_reqs.get(ent_data["entity_code"], [])
            )
            db.add(ent)
            entities_map[ent_data["entity_code"]] = ent

        # 8. Create APIs
        apis_map = {}
        for api_data in result_dict.get("apis", []):
            # API validations
            path = api_data["path"]
            if not path.startswith("/"):
                raise HTTPException(
                    status_code=400,
                    detail=f"API Path '{path}' must start with a forward slash."
                )

            api = ArchitectureApi(
                architecture_id=arch.id,
                api_code=api_data["api_code"],
                name=api_data["name"],
                method=api_data["method"],
                path=path,
                description=api_data["description"],
                request_schema=api_data.get("request_schema"),
                response_schema=api_data.get("response_schema"),
                authentication_required=api_data["authentication_required"],
                source=artifact_source,
                requirements=art_reqs.get(api_data["api_code"], [])
            )
            db.add(api)
            apis_map[api_data["api_code"]] = api

        # 9. Create Decisions (ADRs)
        decisions_map = {}
        for dec_data in result_dict.get("architecture_decisions", []):
            dec = ArchitectureDecision(
                architecture_id=arch.id,
                decision_code=dec_data["decision_code"],
                title=dec_data["title"],
                context=dec_data["context"],
                decision=dec_data["decision"],
                rationale=dec_data["rationale"],
                alternatives=dec_data["alternatives"],
                consequences=dec_data["consequences"],
                source=artifact_source,
                requirements=art_reqs.get(dec_data["decision_code"], [])
            )
            db.add(dec)
            decisions_map[dec_data["decision_code"]] = dec

        # Update Generation details
        gen_record.status = "GENERATED"
        gen_record.architecture_id = arch.id
        gen_record.output_payload = result_dict
        gen_record.completed_at = datetime.now(timezone.utc)
        gen_record.latency_ms = latency_ms
        gen_record.input_tokens = metadata.get("input_tokens")
        gen_record.output_tokens = metadata.get("output_tokens")
        gen_record.total_tokens = metadata.get("total_tokens")

        await db.commit()

    async def _persist_architecture_failure(
        self,
        db: AsyncSession,
        gen_id: uuid.UUID,
        exc: Exception,
        latency_ms: int
    ):
        try:
            gen_record = await db.get(ArchitectureGeneration, gen_id)
            if gen_record:
                gen_record.status = "FAILED"
                gen_record.completed_at = datetime.now(timezone.utc)
                gen_record.latency_ms = latency_ms
                gen_record.error_code = exc.__class__.__name__
                gen_record.error_message = str(exc)[:900]
                await db.commit()
        except Exception as nested_exc:
            print(f"Failed to record execution log: {str(nested_exc)}")

    # --- CRUD Actions ---
    async def approve_architecture(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        arch_id: uuid.UUID,
        user_id: uuid.UUID
    ) -> Architecture:
        arch = await self.repo.get_by_id(db, project_id, arch_id)
        if not arch:
            raise HTTPException(status_code=404, detail="Architecture draft not found.")

        # Immutability Check: Approved architecture cannot be modified/approved again
        if arch.status == "APPROVED":
            raise HTTPException(status_code=409, detail="This architecture version is already approved and immutable.")

        # Immutability Check: Rejected architecture cannot be re-approved
        if arch.status == "REJECTED":
            raise HTTPException(status_code=409, detail="Rejected architectures are immutable and cannot be approved.")

        arch.status = "APPROVED"
        arch.approved_by = user_id
        arch.approved_at = datetime.now(timezone.utc)

        await db.commit()
        await db.refresh(arch)
        return arch

    async def reject_architecture(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        arch_id: uuid.UUID,
        rejection_reason: Optional[str] = None
    ) -> Architecture:
        arch = await self.repo.get_by_id(db, project_id, arch_id)
        if not arch:
            raise HTTPException(status_code=404, detail="Architecture draft not found.")

        if arch.status == "APPROVED":
            raise HTTPException(status_code=409, detail="Approved architectures are immutable and cannot be rejected.")

        if arch.status == "REJECTED":
            raise HTTPException(status_code=409, detail="This architecture version is already rejected and immutable.")

        arch.status = "REJECTED"
        # We can store rejection reasons in description or log it
        if rejection_reason:
            arch.description += f"\n\n[REJECTION REASON]: {rejection_reason}"

        await db.commit()
        await db.refresh(arch)
        return arch

    async def update_component(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        arch_id: uuid.UUID,
        comp_id: uuid.UUID,
        name: Optional[str],
        comp_type: Optional[str],
        description: Optional[str],
        responsibilities: Optional[List[str]],
        technology: Optional[str]
    ) -> ArchitectureComponent:
        arch = await self.repo.get_by_id(db, project_id, arch_id)
        if not arch:
            raise HTTPException(status_code=404, detail="Architecture not found.")

        if arch.status == "APPROVED":
            raise HTTPException(status_code=409, detail="Approved architectures are immutable. Generate a new version.")

        if arch.status == "REJECTED":
            raise HTTPException(status_code=409, detail="Rejected architectures are immutable. Generate a new version.")

        comp = await self.repo.get_component_by_id(db, comp_id)
        if not comp or comp.architecture_id != arch_id:
            raise HTTPException(status_code=404, detail="Component not found.")

        # Track changes (Material updates only)
        has_changes = False
        if name is not None and name.strip() != comp.name:
            comp.name = name.strip()
            has_changes = True
        if comp_type is not None and comp_type.strip() != comp.component_type:
            comp.component_type = comp_type.strip()
            has_changes = True
        if description is not None and description.strip() != comp.description:
            comp.description = description.strip()
            has_changes = True
        if responsibilities is not None and responsibilities != comp.responsibilities:
            comp.responsibilities = responsibilities
            has_changes = True
        if technology is not None and technology.strip() != comp.technology:
            comp.technology = technology.strip()
            has_changes = True

        if has_changes:
            # Transition source provenance to refined
            if comp.source == "AI_GENERATED":
                comp.source = "AI_REFINED"
            elif comp.source == "HUMAN_CREATED":
                comp.source = "HUMAN_REFINED"

        await db.commit()
        await db.refresh(comp)
        return comp

    async def calculate_mapping_coverage(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        arch_id: uuid.UUID
    ) -> float:
        # 1. Total approved requirements
        approved_reqs = await self.req_repo.list_for_project(db, project_id, status_filter="APPROVED")
        if not approved_reqs:
            return 0.0

        # 2. Get the target architecture details
        arch = await self.repo.get_by_id(db, project_id, arch_id)
        if not arch:
            return 0.0

        # 3. Find unique requirement IDs mapped across all components/entities/apis/decisions
        mapped_req_ids = set()

        for comp in arch.components:
            for r in comp.requirements:
                mapped_req_ids.add(r.id)
        for ent in arch.data_entities:
            for r in ent.requirements:
                mapped_req_ids.add(r.id)
        for api in arch.apis:
            for r in api.requirements:
                mapped_req_ids.add(r.id)
        for dec in arch.decisions:
            for r in dec.requirements:
                mapped_req_ids.add(r.id)

        # Calculate coverage ratio
        total_approved = len(approved_reqs)
        mapped_count = sum(1 for req in approved_reqs if req.id in mapped_req_ids)

        return (mapped_count / total_approved) * 100.0
