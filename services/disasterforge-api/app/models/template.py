import uuid
from datetime import datetime
from typing import Any, Dict, List
from sqlalchemy import (
    String,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    CheckConstraint,
    JSON,
    Table,
    Column,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.base import Base

# =====================================================================
# Association table: ApplicationTemplate <-> TechnologyProfile (Many-to-Many)
#
# A template defines APPLICATION STRUCTURE while a technology profile defines
# IMPLEMENTATION TECHNOLOGY. The same template may therefore be realised with
# several different technology stacks (e.g. disaster-response-web with either a
# React/FastAPI/PostgreSQL stack or a React/Node/PostgreSQL stack). A profile
# may likewise be reused across templates. The association table is normalized
# so no single hard-coded stack is assumed.
# =====================================================================

application_template_profiles = Table(
    "application_template_profiles",
    Base.metadata,
    Column(
        "template_id",
        ForeignKey("application_templates.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "profile_id",
        ForeignKey("technology_profiles.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class ApplicationTemplate(Base):
    """
    A generic, reusable application archetype.

    A template describes WHAT KIND OF APPLICATION STRUCTURE is expected
    (e.g. disaster-response-web, emergency-communication, resource-management),
    NOT a generated application instance and NOT any disaster-specific business
    logic. Templates are global platform definitions that any project may
    select from. Versioning makes every definition deterministic for provenance
    and future generation audits.
    """

    __tablename__ = "application_templates"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    code: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )  # stable machine-readable identifier, e.g. disaster-response-web
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    description: Mapped[str | None] = mapped_column(
        String(1000),
        nullable=True
    )
    version: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )  # template version, e.g. 1.0 -- reproducible provenance
    configuration: Mapped[Dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True
    )  # generic structure metadata, NOT executable code
    status: Mapped[str] = mapped_column(
        String(50),
        default="ACTIVE",
        nullable=False
    )  # ACTIVE, INACTIVE -- availability for selection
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
            "code",
            "version",
            name="uq_application_template_code_version",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE')",
            name="ck_application_template_status",
        ),
    )

    # Relationships
    # Technology profiles that may realise this template (many-to-many).
    technology_profiles: Mapped[List["TechnologyProfile"]] = relationship(
        "TechnologyProfile",
        secondary=application_template_profiles,
        back_populates="application_templates",
    )
    # Applications that selected this template (provenance, populated via the
    # Application association injected below).
    applications: Mapped[List["Application"]] = relationship(
        "Application",
        back_populates="template",
    )


class TechnologyProfile(Base):
    """
    A reusable technology-stack definition.

    A profile describes WHAT TECHNOLOGY STACK an application generation should
    target (e.g. React/TypeScript frontend, FastAPI/Python backend, PostgreSQL
    database, REST API) as structured, inert configuration. It never executes
    or installs anything. Profiles are global platform definitions reusable
    across projects.
    """

    __tablename__ = "technology_profiles"

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True,
        default=uuid.uuid4
    )
    code: Mapped[str] = mapped_column(
        String(100),
        nullable=False
    )  # stable machine-readable identifier, e.g. react-fastapi-postgresql
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False
    )
    description: Mapped[str | None] = mapped_column(
        String(1000),
        nullable=True
    )
    version: Mapped[str] = mapped_column(
        String(50),
        nullable=False
    )  # profile version, e.g. 1.0 -- reproducible provenance
    configuration: Mapped[Dict[str, Any] | None] = mapped_column(
        JSON,
        nullable=True
    )  # inert technology selections, validated at the service layer
    status: Mapped[str] = mapped_column(
        String(50),
        default="ACTIVE",
        nullable=False
    )  # ACTIVE, INACTIVE -- availability for selection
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
            "code",
            "version",
            name="uq_technology_profile_code_version",
        ),
        CheckConstraint(
            "status IN ('ACTIVE', 'INACTIVE')",
            name="ck_technology_profile_status",
        ),
    )

    # Relationships
    # Templates that this stack may be used to realise (many-to-many).
    application_templates: Mapped[List["ApplicationTemplate"]] = relationship(
        "ApplicationTemplate",
        secondary=application_template_profiles,
        back_populates="technology_profiles",
    )
    # Applications that selected this profile (provenance, populated via the
    # Application association injected below).
    applications: Mapped[List["Application"]] = relationship(
        "Application",
        back_populates="technology_profile",
    )