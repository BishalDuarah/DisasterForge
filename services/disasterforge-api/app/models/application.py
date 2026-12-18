import uuid
from datetime import datetime
from typing import Dict, Any, List
from sqlalchemy import (
    BigInteger,
    String,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    UniqueConstraint,
    CheckConstraint,
    Index,
    JSON,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base


class Application(Base):
    """
    A generated application scaffold proposed for a DisasterForge project.

    An application belongs to exactly one project and retains provenance to the
    ProjectPlan it is generated from (source_plan). The database enforces that
    the source plan always belongs to the same project as the application.
    """

    __tablename__ = "applications"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    source_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        nullable=True,
        index=True
    ) # provenance: the ProjectPlan this application is generated from
    template_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("application_templates.id", ondelete="RESTRICT"),
        nullable=True,
        index=True
    ) # provenance: the selected ApplicationTemplate (global reusable definition)
    technology_profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("technology_profiles.id", ondelete="RESTRICT"),
        nullable=True,
        index=True
    ) # provenance: the selected TechnologyProfile (global reusable definition)
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    description: Mapped[str | None] = mapped_column(
        String(2000),
        nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(50),
        default="DRAFT",
        nullable=False
    ) # DRAFT, GENERATING, GENERATED, FAILED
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
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False
    )

    __table_args__ = (
        # Composite foreign key: (project_id, source_plan_id) must reference a
        # project_plans row with a matching project_id. This prevents an
        # application from ever referencing a ProjectPlan of another project.
        ForeignKeyConstraint(
            ["project_id", "source_plan_id"],
            ["project_plans.project_id", "project_plans.id"],
            ondelete="RESTRICT",
            name="fk_applications_source_plan_project_scope",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'GENERATING', 'GENERATED', 'FAILED')",
            name="ck_application_status",
        ),
    )

    # Relationships
    project: Mapped["Project"] = relationship(
        "Project",
        back_populates="applications"
    )
    source_plan: Mapped["ProjectPlan | None"] = relationship(
        "ProjectPlan",
        primaryjoin="and_("
        "Application.source_plan_id == ProjectPlan.id, "
        "Application.project_id == ProjectPlan.project_id"
        ")",
        foreign_keys="[Application.source_plan_id, Application.project_id]",
        viewonly=True,
    )
    creator: Mapped["User | None"] = relationship(
        "User",
        foreign_keys=[created_by]
    )
    template: Mapped["ApplicationTemplate | None"] = relationship(
        "ApplicationTemplate",
        back_populates="applications"
    )
    technology_profile: Mapped["TechnologyProfile | None"] = relationship(
        "TechnologyProfile",
        back_populates="applications"
    )
    modules: Mapped[List["ApplicationModule"]] = relationship(
        "ApplicationModule",
        back_populates="application",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    artifacts: Mapped[List["ApplicationArtifact"]] = relationship(
        "ApplicationArtifact",
        back_populates="application",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ApplicationModule(Base):
    """
    A logical module of a generated application.

    A module belongs to exactly one application and carries a stable
    machine-readable code that is unique within that application. A module may
    optionally be traced back to the ProjectPlan task that motivated it.
    """

    __tablename__ = "application_modules"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    module_code: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    ) # stable machine-readable identifier, unique within the application
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    description: Mapped[str | None] = mapped_column(
        String(1000),
        nullable=True
    )
    module_type: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    ) # generic category: BACKEND, FRONTEND, SERVICE, etc.
    source_task_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("project_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    ) # traceability: the project-plan task that motivated this module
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
        UniqueConstraint(
            "application_id",
            "module_code",
            name="uq_application_module_code",
        ),
    )

    # Relationships
    application: Mapped[Application] = relationship(
        Application,
        back_populates="modules"
    )
    source_task: Mapped["ProjectTask | None"] = relationship(
        "ProjectTask"
    )
    artifacts: Mapped[List["ApplicationArtifact"]] = relationship(
        "ApplicationArtifact",
        back_populates="module",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ApplicationArtifact(Base):
    """
    A software artifact that will eventually be generated for an application.

    An artifact belongs to exactly one application and optionally to a module.
    It optionally retains traceability back to the ProjectPlan task that caused
    it to exist. Artifacts are NOT written to the filesystem in this phase;
    content is represented only as metadata.
    """

    __tablename__ = "application_artifacts"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    application_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    generation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("application_generations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )  # the generation that produced this artifact; NULL for legacy / manually created records
    module_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("application_modules.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    ) # optional logical module the artifact belongs to
    source_task_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("project_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    ) # traceability: the project-plan task that caused this artifact
    artifact_path: Mapped[str] = mapped_column(
        String(500),
        nullable=False
    ) # stable artifact path, unique within the application
    artifact_type: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True
    ) # generic category: FILE, CONFIG, SCHEMA, TEMPLATE, etc.
    content_metadata: Mapped[Dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True
    ) # non-source metadata describing the eventual generated content
    size: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )  # size in bytes of the on-disk artifact
    sha256: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )  # SHA-256 hex digest of the on-disk artifact content
    status: Mapped[str] = mapped_column(
        String(50),
        default="PENDING",
        nullable=False
    ) # PENDING, GENERATED, FAILED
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
        # Partial unique: legacy records (generation_id IS NULL) must have unique
        # paths within the application, preserving the original behaviour.
        Index(
            "uq_application_artifact_path",
            "application_id",
            "artifact_path",
            unique=True,
            postgresql_where=text("generation_id IS NULL"),
        ),
        # Per-generation idempotency: artifacts within a single generation must
        # have unique paths; the same relative path across different generations
        # is explicitly allowed.
        Index(
            "uq_application_artifact_generation_path",
            "generation_id",
            "artifact_path",
            unique=True,
            postgresql_where=text("generation_id IS NOT NULL"),
        ),
        CheckConstraint(
            "status IN ('PENDING', 'GENERATED', 'FAILED')",
            name="ck_application_artifact_status",
        ),
    )

    # Relationships
    application: Mapped[Application] = relationship(
        Application,
        back_populates="artifacts"
    )
    generation: Mapped["ApplicationGeneration | None"] = relationship(
        "ApplicationGeneration",
    )
    module: Mapped["ApplicationModule | None"] = relationship(
        ApplicationModule,
        back_populates="artifacts"
    )
    source_task: Mapped["ProjectTask | None"] = relationship(
        "ProjectTask"
    )


# Inject relationship back to Project
from app.models.project import Project
Project.applications = relationship(
    "Application",
    back_populates="project",
    cascade="all, delete-orphan"
)

# Imported after mapper definitions so string-based relationship expressions
# (primaryjoin / remote_side) can resolve these class names at configure time.
from app.models.plan import ProjectPlan, ProjectTask  # noqa: E402
from app.models.template import ApplicationTemplate, TechnologyProfile  # noqa: E402
from app.models.application_generation import ApplicationGeneration  # noqa: E402