import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, UniqueConstraint, Table, Column, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base

# Many-to-many join table for UseCase -> Requirement traceability
use_case_requirements = Table(
    "use_case_requirements",
    Base.metadata,
    Column(
        "use_case_id",
        ForeignKey("use_cases.id", ondelete="CASCADE"),
        primary_key=True,
        index=True
    ),
    Column(
        "requirement_id",
        ForeignKey("requirements.id", ondelete="CASCADE"),
        primary_key=True,
        index=True
    )
)

class UseCase(Base):
    __tablename__ = "use_cases"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("project_actors.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    use_case_code: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )
    title: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    description: Mapped[str] = mapped_column(
        String(1000),
        nullable=False
    )
    priority: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )
    source: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # AI_GENERATED, HUMAN_CREATED, AI_REFINED, HUMAN_REFINED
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
        UniqueConstraint("project_id", "use_case_code", name="uq_project_use_case_code"),
    )

    # Relationships
    project = relationship("Project")
    actor = relationship("ProjectActor", back_populates="use_cases")
    requirements = relationship("Requirement", secondary=use_case_requirements, back_populates="use_cases")
