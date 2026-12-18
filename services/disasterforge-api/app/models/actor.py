import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base

class ProjectActor(Base):
    __tablename__ = "project_actors"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    description: Mapped[str] = mapped_column(
        String(1000),
        nullable=False
    )
    actor_type: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # HUMAN, ORGANIZATION, SYSTEM, EXTERNAL_SERVICE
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
        UniqueConstraint("project_id", "name", name="uq_project_actor_name"),
    )

    # Relationships
    project = relationship("Project")
    use_cases = relationship("UseCase", back_populates="actor")
