import uuid
from datetime import datetime
from typing import Dict, Any, List
from sqlalchemy import String, DateTime, ForeignKey, UniqueConstraint, func, JSON, Boolean, Table, Column, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base

# =====================================================================
# Traceability Mapping Tables (Many-to-Many Relationships)
# =====================================================================

component_requirements = Table(
    "component_requirements",
    Base.metadata,
    Column("component_id", ForeignKey("architecture_components.id", ondelete="CASCADE"), primary_key=True),
    Column("requirement_id", ForeignKey("requirements.id", ondelete="CASCADE"), primary_key=True)
)

data_entity_requirements = Table(
    "data_entity_requirements",
    Base.metadata,
    Column("data_entity_id", ForeignKey("architecture_data_entities.id", ondelete="CASCADE"), primary_key=True),
    Column("requirement_id", ForeignKey("requirements.id", ondelete="CASCADE"), primary_key=True)
)

api_requirements = Table(
    "api_requirements",
    Base.metadata,
    Column("api_id", ForeignKey("architecture_apis.id", ondelete="CASCADE"), primary_key=True),
    Column("requirement_id", ForeignKey("requirements.id", ondelete="CASCADE"), primary_key=True)
)

decision_requirements = Table(
    "decision_requirements",
    Base.metadata,
    Column("decision_id", ForeignKey("architecture_decisions.id", ondelete="CASCADE"), primary_key=True),
    Column("requirement_id", ForeignKey("requirements.id", ondelete="CASCADE"), primary_key=True)
)

# =====================================================================
# Core Domain Models
# =====================================================================

class Architecture(Base):
    __tablename__ = "architectures"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )
    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    description: Mapped[str] = mapped_column(
        String(2000),
        nullable=False
    )
    architecture_style: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    ) # MODULAR_MONOLITH, LAYERED, MICROSERVICES, EVENT_DRIVEN, SERVERLESS, HYBRID, OTHER
    status: Mapped[str] = mapped_column(
        String(50),
        default="DRAFT",
        nullable=False
    ) # DRAFT, IN_REVIEW, APPROVED, REJECTED
    source: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # AI_GENERATED, HUMAN_CREATED, AI_REFINED, HUMAN_REFINED
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    approved_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    __table_args__ = (
        UniqueConstraint("project_id", "version", name="uq_project_architecture_version"),
    )

    # Relationships
    project = relationship("Project", back_populates="architectures")
    creator = relationship("User", foreign_keys=[created_by])
    approver = relationship("User", foreign_keys=[approved_by])
    components = relationship("ArchitectureComponent", back_populates="architecture", cascade="all, delete-orphan")
    component_relationships = relationship("ComponentRelationship", back_populates="architecture", cascade="all, delete-orphan")
    data_entities = relationship("ArchitectureDataEntity", back_populates="architecture", cascade="all, delete-orphan")
    apis = relationship("ArchitectureApi", back_populates="architecture", cascade="all, delete-orphan")
    decisions = relationship("ArchitectureDecision", back_populates="architecture", cascade="all, delete-orphan")


class ArchitectureComponent(Base):
    __tablename__ = "architecture_components"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    architecture_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("architectures.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    component_code: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    component_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    ) # FRONTEND, BACKEND, SERVICE, DATABASE, etc.
    description: Mapped[str] = mapped_column(
        String(1000),
        nullable=False
    )
    responsibilities: Mapped[List[str]] = mapped_column(
        JSON,
        nullable=False
    ) # List of strings
    technology: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    source: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # AI_GENERATED, AI_REFINED, HUMAN_CREATED, HUMAN_REFINED
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    architecture = relationship("Architecture", back_populates="components")
    requirements = relationship("Requirement", secondary=component_requirements)


class ComponentRelationship(Base):
    __tablename__ = "component_relationships"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    architecture_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("architectures.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    source_component_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("architecture_components.id", ondelete="CASCADE"),
        nullable=False
    )
    target_component_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("architecture_components.id", ondelete="CASCADE"),
        nullable=False
    )
    relationship_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    ) # DEPENDS_ON, CALLS, PUBLISHES_TO, SUBSCRIBES_TO, READS_FROM, WRITES_TO, AUTHENTICATES_WITH
    description: Mapped[str] = mapped_column(
        String(500),
        nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    architecture = relationship("Architecture", back_populates="component_relationships")
    source_component = relationship("ArchitectureComponent", foreign_keys=[source_component_id])
    target_component = relationship("ArchitectureComponent", foreign_keys=[target_component_id])


class ArchitectureDataEntity(Base):
    __tablename__ = "architecture_data_entities"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    architecture_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("architectures.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    entity_code: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    description: Mapped[str] = mapped_column(
        String(1000),
        nullable=False
    )
    attributes: Mapped[Dict[str, str]] = mapped_column(
        JSON,
        nullable=False
    ) # JSON object mapping name -> type
    source: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # AI_GENERATED, AI_REFINED, HUMAN_CREATED, HUMAN_REFINED
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    architecture = relationship("Architecture", back_populates="data_entities")
    requirements = relationship("Requirement", secondary=data_entity_requirements)


class ArchitectureApi(Base):
    __tablename__ = "architecture_apis"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    architecture_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("architectures.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    api_code: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    method: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # GET, POST, PUT, PATCH, DELETE
    path: Mapped[str] = mapped_column(
        String(500),
        nullable=False
    )
    description: Mapped[str] = mapped_column(
        String(1000),
        nullable=False
    )
    request_schema: Mapped[Dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True
    )
    response_schema: Mapped[Dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True
    )
    authentication_required: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        nullable=False
    )
    source: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # AI_GENERATED, AI_REFINED, HUMAN_CREATED, HUMAN_REFINED
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    architecture = relationship("Architecture", back_populates="apis")
    requirements = relationship("Requirement", secondary=api_requirements)


class ArchitectureDecision(Base):
    __tablename__ = "architecture_decisions"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    architecture_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("architectures.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    decision_code: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )
    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    context: Mapped[str] = mapped_column(
        String(2000),
        nullable=False
    )
    decision: Mapped[str] = mapped_column(
        String(2000),
        nullable=False
    )
    rationale: Mapped[str] = mapped_column(
        String(2000),
        nullable=False
    )
    alternatives: Mapped[str] = mapped_column(
        String(2000),
        nullable=False
    )
    consequences: Mapped[str] = mapped_column(
        String(2000),
        nullable=False
    )
    source: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # AI_GENERATED, AI_REFINED, HUMAN_CREATED, HUMAN_REFINED
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    # Relationships
    architecture = relationship("Architecture", back_populates="decisions")
    requirements = relationship("Requirement", secondary=decision_requirements)


class ArchitectureGeneration(Base):
    __tablename__ = "architecture_generations"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    architecture_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("architectures.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    agent_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    ) # e.g. ArchitectureAnalystAgent
    agent_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # e.g. architecture-analyst-v1
    prompt_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # e.g. 1.0
    input_payload: Mapped[Dict[str, Any]] = mapped_column(
        JSON,
        nullable=False
    ) # JSON dump of raw input context
    approved_requirement_snapshot: Mapped[List[Dict[str, Any]]] = mapped_column(
        JSON,
        nullable=False
    ) # JSON snapshot of approved requirements at generation time
    output_payload: Mapped[Dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True
    ) # JSON dump of parsed structured outputs
    model_provider: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # gemini, mock, etc.
    model_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default="RUNNING",
        nullable=False
    ) # RUNNING, GENERATED, FAILED
    latency_ms: Mapped[int | None] = mapped_column(
        nullable=True
    )
    input_tokens: Mapped[int | None] = mapped_column(
        nullable=True
    )
    output_tokens: Mapped[int | None] = mapped_column(
        nullable=True
    )
    total_tokens: Mapped[int | None] = mapped_column(
        nullable=True
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(
        String(1000),
        nullable=True
    )

    # Relationships
    project = relationship("Project")
    architecture = relationship("Architecture")
    creator = relationship("User")

# Inject relationship back to Project
from app.models.project import Project
Project.architectures = relationship("Architecture", back_populates="project", cascade="all, delete-orphan")
