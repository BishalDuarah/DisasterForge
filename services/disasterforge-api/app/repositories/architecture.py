import uuid
from datetime import datetime, timezone
from typing import List, Optional, Dict, Any
from sqlalchemy import select, and_, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from app.models.architecture import (
    Architecture,
    ArchitectureComponent,
    ComponentRelationship,
    ArchitectureDataEntity,
    ArchitectureApi,
    ArchitectureDecision,
    ArchitectureGeneration
)

class ArchitectureRepository:
    async def get_by_id(self, db: AsyncSession, project_id: uuid.UUID, arch_id: uuid.UUID) -> Architecture | None:
        stmt = (
            select(Architecture)
            .filter(and_(Architecture.project_id == project_id, Architecture.id == arch_id))
            .options(
                selectinload(Architecture.components).selectinload(ArchitectureComponent.requirements),
                selectinload(Architecture.component_relationships),
                selectinload(Architecture.data_entities).selectinload(ArchitectureDataEntity.requirements),
                selectinload(Architecture.apis).selectinload(ArchitectureApi.requirements),
                selectinload(Architecture.decisions).selectinload(ArchitectureDecision.requirements)
            )
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def get_by_version(self, db: AsyncSession, project_id: uuid.UUID, version: int) -> Architecture | None:
        stmt = (
            select(Architecture)
            .filter(and_(Architecture.project_id == project_id, Architecture.version == version))
            .options(
                selectinload(Architecture.components).selectinload(ArchitectureComponent.requirements),
                selectinload(Architecture.component_relationships),
                selectinload(Architecture.data_entities).selectinload(ArchitectureDataEntity.requirements),
                selectinload(Architecture.apis).selectinload(ArchitectureApi.requirements),
                selectinload(Architecture.decisions).selectinload(ArchitectureDecision.requirements)
            )
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def get_max_version(self, db: AsyncSession, project_id: uuid.UUID) -> int:
        stmt = select(func.max(Architecture.version)).filter(Architecture.project_id == project_id)
        res = await db.execute(stmt)
        val = res.scalar()
        return val if val is not None else 0

    async def list_for_project(self, db: AsyncSession, project_id: uuid.UUID) -> List[Architecture]:
        stmt = (
            select(Architecture)
            .filter(Architecture.project_id == project_id)
            .options(
                selectinload(Architecture.components).selectinload(ArchitectureComponent.requirements),
                selectinload(Architecture.component_relationships),
                selectinload(Architecture.data_entities).selectinload(ArchitectureDataEntity.requirements),
                selectinload(Architecture.apis).selectinload(ArchitectureApi.requirements),
                selectinload(Architecture.decisions).selectinload(ArchitectureDecision.requirements)
            )
            .order_by(Architecture.version.desc())
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    # --- Component Updates Helper ---
    async def get_component_by_id(self, db: AsyncSession, component_id: uuid.UUID) -> ArchitectureComponent | None:
        stmt = select(ArchitectureComponent).filter(ArchitectureComponent.id == component_id).options(
            selectinload(ArchitectureComponent.requirements)
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    # --- Generations ---
    async def get_generation(self, db: AsyncSession, project_id: uuid.UUID, gen_id: uuid.UUID) -> ArchitectureGeneration | None:
        stmt = select(ArchitectureGeneration).filter(
            and_(ArchitectureGeneration.project_id == project_id, ArchitectureGeneration.id == gen_id)
        )
        res = await db.execute(stmt)
        return res.scalars().first()

    async def list_generations(self, db: AsyncSession, project_id: uuid.UUID) -> List[ArchitectureGeneration]:
        stmt = (
            select(ArchitectureGeneration)
            .filter(ArchitectureGeneration.project_id == project_id)
            .order_by(ArchitectureGeneration.created_at.desc())
        )
        res = await db.execute(stmt)
        return list(res.scalars().all())

    async def get_generation_id_for_architecture(
        self, db: AsyncSession, project_id: uuid.UUID, arch_id: uuid.UUID
    ) -> Optional[uuid.UUID]:
        """Optional latest GENERATED generation that produced the given architecture.

        Used to establish refinement lineage. Returns None when the base
        architecture has no linked successful generation.
        """
        stmt = (
            select(ArchitectureGeneration.id)
            .filter(
                and_(
                    ArchitectureGeneration.project_id == project_id,
                    ArchitectureGeneration.architecture_id == arch_id,
                    ArchitectureGeneration.status == "GENERATED",
                )
            )
            .order_by(ArchitectureGeneration.created_at.asc())
            .limit(1)
        )
        res = await db.execute(stmt)
        return res.scalar_one_or_none()

    async def create_generation(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        agent_type: str,
        agent_version: str,
        prompt_version: str,
        input_payload: Dict[str, Any],
        approved_requirement_snapshot: List[Dict[str, Any]],
        model_provider: str,
        model_name: str,
        created_by: Optional[uuid.UUID] = None
    ) -> ArchitectureGeneration:
        db_obj = ArchitectureGeneration(
            project_id=project_id,
            agent_type=agent_type,
            agent_version=agent_version,
            prompt_version=prompt_version,
            input_payload=input_payload,
            approved_requirement_snapshot=approved_requirement_snapshot,
            model_provider=model_provider,
            model_name=model_name,
            status="RUNNING",
            created_by=created_by
        )
        db.add(db_obj)
        return db_obj
