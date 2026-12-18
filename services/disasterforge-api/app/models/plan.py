import uuid
from datetime import datetime
from typing import Dict, Any, List
from sqlalchemy import String, DateTime, ForeignKey, UniqueConstraint, func, JSON, Boolean, Table, Column, Integer, Float
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base

# =====================================================================
# Traceability Mapping Tables (Many-to-Many Relationships)
# =====================================================================

task_requirements = Table(
    "task_requirements",
    Base.metadata,
    Column("task_id", ForeignKey("project_tasks.id", ondelete="CASCADE"), primary_key=True),
    Column("requirement_id", ForeignKey("requirements.id", ondelete="CASCADE"), primary_key=True)
)

epic_requirements = Table(
    "epic_requirements",
    Base.metadata,
    Column("epic_id", ForeignKey("project_epics.id", ondelete="CASCADE"), primary_key=True),
    Column("requirement_id", ForeignKey("requirements.id", ondelete="CASCADE"), primary_key=True)
)

milestone_requirements = Table(
    "milestone_requirements",
    Base.metadata,
    Column("milestone_id", ForeignKey("project_milestones.id", ondelete="CASCADE"), primary_key=True),
    Column("requirement_id", ForeignKey("requirements.id", ondelete="CASCADE"), primary_key=True)
)

task_components = Table(
    "task_components",
    Base.metadata,
    Column("task_id", ForeignKey("project_tasks.id", ondelete="CASCADE"), primary_key=True),
    Column("component_id", ForeignKey("architecture_components.id", ondelete="CASCADE"), primary_key=True)
)

task_apis = Table(
    "task_apis",
    Base.metadata,
    Column("task_id", ForeignKey("project_tasks.id", ondelete="CASCADE"), primary_key=True),
    Column("api_id", ForeignKey("architecture_apis.id", ondelete="CASCADE"), primary_key=True)
)

task_data_entities = Table(
    "task_data_entities",
    Base.metadata,
    Column("task_id", ForeignKey("project_tasks.id", ondelete="CASCADE"), primary_key=True),
    Column("data_entity_id", ForeignKey("architecture_data_entities.id", ondelete="CASCADE"), primary_key=True)
)


# =====================================================================
# Project Plan Model
# =====================================================================

class ProjectPlan(Base):
    __tablename__ = "project_plans"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(String(2000), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="DRAFT", nullable=False)  # DRAFT, IN_REVIEW, APPROVED, REJECTED
    source: Mapped[str] = mapped_column(String(50), nullable=False)  # AI_GENERATED, AI_REFINED, HUMAN_CREATED, HUMAN_REFINED

    source_architecture_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("architectures.id", ondelete="RESTRICT"), nullable=False, index=True)
    source_architecture_version: Mapped[int] = mapped_column(Integer, nullable=False)

    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    project: Mapped["Project"] = relationship("Project")
    milestones: Mapped[List["ProjectMilestone"]] = relationship("ProjectMilestone", back_populates="plan", cascade="all, delete-orphan", passive_deletes=True)
    epics: Mapped[List["ProjectEpic"]] = relationship("ProjectEpic", back_populates="plan", cascade="all, delete-orphan", passive_deletes=True)
    tasks: Mapped[List["ProjectTask"]] = relationship("ProjectTask", back_populates="plan", foreign_keys="[ProjectTask.plan_id]", cascade="all, delete-orphan", passive_deletes=True)
    dependencies: Mapped[List["ProjectTaskDependency"]] = relationship("ProjectTaskDependency", back_populates="plan", cascade="all, delete-orphan", passive_deletes=True)
    generations: Mapped[List["ProjectPlanGeneration"]] = relationship("ProjectPlanGeneration", back_populates="plan", cascade="all, delete-orphan", passive_deletes=True)

    __table_args__ = (
        UniqueConstraint("project_id", "version", name="uq_project_plan_version"),
    )


# =====================================================================
# Project Milestone Model
# =====================================================================

class ProjectMilestone(Base):
    __tablename__ = "project_milestones"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    milestone_code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(String(2000), nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    target_description: Mapped[str] = mapped_column(String(2000), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)  # AI_GENERATED, AI_REFINED, HUMAN_CREATED, HUMAN_REFINED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    plan: Mapped[ProjectPlan] = relationship(ProjectPlan, back_populates="milestones")
    epics: Mapped[List["ProjectEpic"]] = relationship("ProjectEpic", back_populates="milestone")
    requirements: Mapped[List["Requirement"]] = relationship("Requirement", secondary=milestone_requirements)


# =====================================================================
# Project Epic Model
# =====================================================================

class ProjectEpic(Base):
    __tablename__ = "project_epics"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    milestone_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("project_milestones.id", ondelete="SET NULL"), nullable=True, index=True)
    epic_code: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(String(2000), nullable=False)
    priority: Mapped[str] = mapped_column(String(50), nullable=False)  # CRITICAL, HIGH, MEDIUM, LOW
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)  # AI_GENERATED, AI_REFINED, HUMAN_CREATED, HUMAN_REFINED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    plan: Mapped[ProjectPlan] = relationship(ProjectPlan, back_populates="epics")
    milestone: Mapped[ProjectMilestone | None] = relationship(ProjectMilestone, back_populates="epics")
    tasks: Mapped[List["ProjectTask"]] = relationship("ProjectTask", back_populates="epic")
    requirements: Mapped[List["Requirement"]] = relationship("Requirement", secondary=epic_requirements)


# =====================================================================
# Project Task Model
# =====================================================================

class ProjectTask(Base):
    __tablename__ = "project_tasks"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    epic_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("project_epics.id", ondelete="SET NULL"), nullable=True, index=True)
    parent_task_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("project_tasks.id", ondelete="CASCADE"), nullable=True, index=True)
    task_code: Mapped[str] = mapped_column(String(50), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(String(2000), nullable=False)
    task_type: Mapped[str] = mapped_column(String(50), nullable=False)  # FEATURE, BACKEND, FRONTEND, DATABASE, API, AI, TESTING, DOCUMENTATION, DEVOPS, SECURITY, INTEGRATION, RESEARCH, OTHER
    priority: Mapped[str] = mapped_column(String(50), nullable=False)  # CRITICAL, HIGH, MEDIUM, LOW
    status: Mapped[str] = mapped_column(String(50), default="TODO", nullable=False)  # TODO, IN_PROGRESS, BLOCKED, COMPLETED, CANCELLED
    estimated_effort: Mapped[float] = mapped_column(Float, nullable=False)
    effort_unit: Mapped[str] = mapped_column(String(50), nullable=False)  # HOURS, DAYS, STORY_POINTS
    order_index: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)  # AI_GENERATED, AI_REFINED, HUMAN_CREATED, HUMAN_REFINED
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    plan: Mapped[ProjectPlan] = relationship(ProjectPlan, back_populates="tasks", foreign_keys=[plan_id])
    epic: Mapped[ProjectEpic | None] = relationship(ProjectEpic, back_populates="tasks")

    parent_task: Mapped["ProjectTask | None"] = relationship("ProjectTask", remote_side=[id], back_populates="subtasks")
    subtasks: Mapped[List["ProjectTask"]] = relationship("ProjectTask", back_populates="parent_task", cascade="all, delete-orphan", passive_deletes=True)

    requirements: Mapped[List["Requirement"]] = relationship("Requirement", secondary=task_requirements)
    components: Mapped[List["ArchitectureComponent"]] = relationship("ArchitectureComponent", secondary=task_components)
    apis: Mapped[List["ArchitectureApi"]] = relationship("ArchitectureApi", secondary=task_apis)
    data_entities: Mapped[List["ArchitectureDataEntity"]] = relationship("ArchitectureDataEntity", secondary=task_data_entities)

    predecessor_dependencies: Mapped[List["ProjectTaskDependency"]] = relationship(
        "ProjectTaskDependency",
        foreign_keys="[ProjectTaskDependency.predecessor_task_id]",
        back_populates="predecessor",
        cascade="all, delete-orphan"
    )
    successor_dependencies: Mapped[List["ProjectTaskDependency"]] = relationship(
        "ProjectTaskDependency",
        foreign_keys="[ProjectTaskDependency.successor_task_id]",
        back_populates="successor",
        cascade="all, delete-orphan"
    )


# =====================================================================
# Project Task Dependency Model
# =====================================================================

class ProjectTaskDependency(Base):
    __tablename__ = "project_task_dependencies"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    predecessor_task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    successor_task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    dependency_type: Mapped[str] = mapped_column(String(50), nullable=False)  # BLOCKS, DEPENDS_ON, RELATED_TO
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    plan: Mapped[ProjectPlan] = relationship(ProjectPlan, back_populates="dependencies")
    predecessor: Mapped[ProjectTask] = relationship(ProjectTask, foreign_keys=[predecessor_task_id], back_populates="predecessor_dependencies")
    successor: Mapped[ProjectTask] = relationship(ProjectTask, foreign_keys=[successor_task_id], back_populates="successor_dependencies")


# =====================================================================
# Project Plan Generation Model
# =====================================================================

class ProjectPlanGeneration(Base):
    __tablename__ = "project_plan_generations"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    plan_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("project_plans.id", ondelete="SET NULL"), nullable=True, index=True)

    source_architecture_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("architectures.id", ondelete="RESTRICT"), nullable=False, index=True)
    source_architecture_version: Mapped[int] = mapped_column(Integer, nullable=False)

    agent_type: Mapped[str] = mapped_column(String(100), nullable=False)
    agent_version: Mapped[str] = mapped_column(String(50), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(50), nullable=False)
    input_payload: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)
    approved_requirement_snapshot: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, nullable=False)
    approved_architecture_snapshot: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)
    output_payload: Mapped[Dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    model_provider: Mapped[str] = mapped_column(String(50), nullable=False)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)  # RUNNING, GENERATED, FAILED
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    plan: Mapped[ProjectPlan | None] = relationship(ProjectPlan, back_populates="generations")
