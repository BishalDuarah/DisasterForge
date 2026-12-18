"""
Sprint 5.3D — Application Generation persistence model.

The audit/lifecycle wrapper around a validated ``GenerationSpecification``.

This model describes WHAT generation attempt happened, from WHICH approved
sources, using WHICH template/profile, with WHICH AI metadata, and WHAT
specification resulted. It is intentionally distinct from the Sprint 5.1
``Application`` model: a generation record does NOT create an application.

The accepted lifecycle is:

    RUNNING -> GENERATED
    RUNNING -> FAILED

No other transition is allowed. Once a record reaches ``GENERATED`` its
specification and source provenance are immutable for audit purposes.
"""
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import (
    String,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    CheckConstraint,
    JSON,
    Integer,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ApplicationGeneration(Base):
    """
    A single auditable generation attempt for an application/project.

    Persists:
      - project provenance (project + source approved ProjectPlan)
      - selection provenance (ApplicationTemplate + TechnologyProfile)
      - AI metadata (agent version, prompt version, provider, model, tokens)
      - the validated GenerationSpecification as JSON (only on success)
      - a deterministic input snapshot for auditability
    """

    __tablename__ = "application_generations"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    source_plan_id: Mapped[uuid.UUID] = mapped_column(
        nullable=False,
        index=True
    )  # provenance: the approved ProjectPlan this generation is based on
    source_plan_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )  # provenance snapshot of the approved plan version
    template_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("application_templates.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )  # provenance: the selected ApplicationTemplate (global reusable definition)
    technology_profile_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("technology_profiles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )  # provenance: the selected TechnologyProfile (global reusable definition)
    status: Mapped[str] = mapped_column(
        String(50),
        default="RUNNING",
        nullable=False
    )  # RUNNING, GENERATED, FAILED
    specification: Mapped[Dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True
    )  # serialized validated GenerationSpecification (model_dump(mode="json")), set on success
    agent_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )  # e.g. GenerationSpecificationAgent
    agent_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )  # e.g. generation-specification-v1
    prompt_version: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )  # e.g. 1.0
    provider: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )  # gemini, mock, etc.
    model: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )
    user_request: Mapped[str] = mapped_column(
        String(2000),
        default="",
        nullable=False
    )
    input_snapshot: Mapped[Dict[str, Any]] = mapped_column(
        JSON,
        nullable=False
    )  # deterministic snapshot of generation inputs (no ORM objects, no secrets)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    latency_ms: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True
    )
    input_tokens: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True
    )
    output_tokens: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True
    )
    total_tokens: Mapped[int | None] = mapped_column(
        Integer,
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

    __table_args__ = (
        # Composite foreign key: (project_id, source_plan_id) must reference a
        # project_plans row with a matching project_id. This prevents a
        # generation record from pointing at a ProjectPlan of another project.
        ForeignKeyConstraint(
            ["project_id", "source_plan_id"],
            ["project_plans.project_id", "project_plans.id"],
            ondelete="RESTRICT",
            name="fk_application_generations_source_plan_project_scope",
        ),
        CheckConstraint(
            "status IN ('RUNNING', 'GENERATED', 'FAILED')",
            name="ck_application_generation_status",
        ),
    )

    # Relationships
    project: Mapped["Project"] = relationship(
        "Project"
    )
    source_plan: Mapped["ProjectPlan | None"] = relationship(
        "ProjectPlan",
        primaryjoin="and_("
        "ApplicationGeneration.source_plan_id == ProjectPlan.id, "
        "ApplicationGeneration.project_id == ProjectPlan.project_id"
        ")",
        foreign_keys="[ApplicationGeneration.source_plan_id, ApplicationGeneration.project_id]",
        viewonly=True,
    )
    template: Mapped["ApplicationTemplate | None"] = relationship(
        "ApplicationTemplate"
    )
    technology_profile: Mapped["TechnologyProfile | None"] = relationship(
        "TechnologyProfile"
    )
    creator: Mapped["User | None"] = relationship(
        "User",
        foreign_keys=[created_by]
    )
    artifacts: Mapped[list["ApplicationArtifact"]] = relationship(
        "ApplicationArtifact",
        overlaps="generation",
    )


# Imported after mapper definitions so string-based relationship expressions
# (primaryjoin) can resolve these class names at configure time.
from app.models.project import Project  # noqa: E402
from app.models.plan import ProjectPlan  # noqa: E402
from app.models.template import ApplicationTemplate, TechnologyProfile  # noqa: E402
from app.models.user import User  # noqa: E402
from app.models.application import ApplicationArtifact  # noqa: E402