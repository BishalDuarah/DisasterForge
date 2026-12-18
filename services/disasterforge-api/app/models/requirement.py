import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base

class Requirement(Base):
    __tablename__ = "requirements"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    requirement_code: Mapped[str] = mapped_column(
        String(50),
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
    requirement_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # FUNCTIONAL, NON_FUNCTIONAL, CONSTRAINT
    priority: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # LOW, MEDIUM, HIGH, CRITICAL
    source: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # AI_GENERATED, HUMAN_CREATED, AI_REFINED, HUMAN_REFINED
    status: Mapped[str] = mapped_column(
        String(50),
        default="DRAFT",
        nullable=False
    ) # DRAFT, IN_REVIEW, APPROVED, REJECTED
    confidence: Mapped[float | None] = mapped_column(
        nullable=True
    ) # model-reported confidence score, Null for humans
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
        UniqueConstraint("project_id", "requirement_code", name="uq_project_requirement_code"),
    )

    # Relationships
    project = relationship("Project", back_populates="requirements")
    user_stories = relationship("UserStory", back_populates="requirement")
    use_cases = relationship("UseCase", secondary="use_case_requirements", back_populates="requirements")

# Inject relationship back to Project
from app.models.project import Project
Project.requirements = relationship("Requirement", back_populates="project", cascade="all, delete-orphan")
