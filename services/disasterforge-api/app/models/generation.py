import uuid
from datetime import datetime
from typing import Dict, Any
from sqlalchemy import String, DateTime, ForeignKey, JSON, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base

class RequirementGeneration(Base):
    __tablename__ = "requirement_generations"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    agent_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    ) # e.g. RequirementAnalystAgent
    agent_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # e.g. requirement-analyst-v1
    prompt_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # e.g. 1.0
    input_payload: Mapped[Dict[str, Any]] = mapped_column(
        JSON,
        nullable=False
    ) # JSON dump of raw input context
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
    creator = relationship("User")
