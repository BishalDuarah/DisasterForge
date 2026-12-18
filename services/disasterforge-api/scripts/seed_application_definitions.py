"""Explicit entry point for the canonical application catalog bootstrap.

Runs the reusable application-level bootstrap
(app.services.catalog_bootstrap.bootstrap_canonical_catalog) against the
configured database, then prints a read-only verification summary for the
canonical catalog records only.

Scope: canonical ApplicationTemplate, canonical TechnologyProfile and their
association. No project, plan or application-generation data is read or
written.

Idempotent and non-destructive: existing canonical records are reused,
conflicting records fail the run, and nothing is ever deleted, truncated or
modified. Requires no authentication and contains no secrets.

Usage (from services/disasterforge-api):
    python scripts/seed_application_definitions.py
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import func, select  # noqa: E402

from app.db.session import async_session_maker  # noqa: E402
# Import the full model graph so SQLAlchemy's mapper registry resolves all
# string-based relationships (mirrors alembic/env.py).
from app.models.user import User  # noqa: E402,F401
from app.models.organization import Organization, OrganizationMembership  # noqa: E402,F401
from app.models.project import Project, ProjectMembership  # noqa: E402,F401
from app.models.requirement import Requirement  # noqa: E402,F401
from app.models.user_story import UserStory, AcceptanceCriterion  # noqa: E402,F401
from app.models.actor import ProjectActor  # noqa: E402,F401
from app.models.use_case import UseCase, use_case_requirements  # noqa: E402,F401
from app.models.generation import RequirementGeneration  # noqa: E402,F401
from app.models.architecture import (  # noqa: E402,F401
    Architecture,
    ArchitectureComponent,
    ComponentRelationship,
    ArchitectureDataEntity,
    ArchitectureApi,
    ArchitectureDecision,
    ArchitectureGeneration,
)
from app.models.plan import (  # noqa: E402,F401
    ProjectPlan,
    ProjectMilestone,
    ProjectEpic,
    ProjectTask,
    ProjectTaskDependency,
    ProjectPlanGeneration,
)
from app.models.application import Application  # noqa: E402,F401
from app.models.template import (  # noqa: E402,F401
    ApplicationTemplate,
    TechnologyProfile,
    application_template_profiles,
)
from app.models.application_generation import ApplicationGeneration  # noqa: E402,F401
from app.repositories.template import (  # noqa: E402
    ApplicationTemplateRepository,
    TechnologyProfileRepository,
)
from app.services.catalog_bootstrap import (  # noqa: E402
    CANONICAL_TECHNOLOGY_PROFILE,
    CANONICAL_TEMPLATE,
    CatalogBootstrapConflictError,
    bootstrap_canonical_catalog,
)


async def main() -> None:
    template_repo = ApplicationTemplateRepository()
    profile_repo = TechnologyProfileRepository()

    async with async_session_maker() as db:
        try:
            result = await bootstrap_canonical_catalog(db)
        except CatalogBootstrapConflictError as exc:
            print(f"BOOTSTRAP_CONFLICT: {exc}")
            raise SystemExit(1) from exc

        template_action = "CREATED" if result.template_created else "EXISTS"
        print(
            f"TEMPLATE_{template_action} |",
            result.template.id,
            result.template.code,
            result.template.version,
            result.template.status,
        )
        profile_action = "CREATED" if result.technology_profile_created else "EXISTS"
        print(
            f"PROFILE_{profile_action} |",
            result.technology_profile.id,
            result.technology_profile.code,
            result.technology_profile.version,
            result.technology_profile.status,
        )
        association_action = "CREATED" if result.association_created else "EXISTS"
        print(
            f"ASSOCIATION_{association_action} |",
            result.template.id,
            "<->",
            result.technology_profile.id,
        )

        print("\n--- VERIFICATION (read-only) ---")
        template = await template_repo.get_by_code_version(
            db, CANONICAL_TEMPLATE["code"], CANONICAL_TEMPLATE["version"]
        )
        profile = await profile_repo.get_by_code_version(
            db,
            CANONICAL_TECHNOLOGY_PROFILE["code"],
            CANONICAL_TECHNOLOGY_PROFILE["version"],
        )
        template_rows = (
            await db.execute(
                select(func.count())
                .select_from(ApplicationTemplate)
                .where(
                    ApplicationTemplate.code == CANONICAL_TEMPLATE["code"],
                    ApplicationTemplate.version == CANONICAL_TEMPLATE["version"],
                )
            )
        ).scalar_one()
        profile_rows = (
            await db.execute(
                select(func.count())
                .select_from(TechnologyProfile)
                .where(
                    TechnologyProfile.code == CANONICAL_TECHNOLOGY_PROFILE["code"],
                    TechnologyProfile.version
                    == CANONICAL_TECHNOLOGY_PROFILE["version"],
                )
            )
        ).scalar_one()
        association_rows = (
            await db.execute(
                select(func.count())
                .select_from(application_template_profiles)
                .where(
                    application_template_profiles.c.template_id == template.id,
                    application_template_profiles.c.profile_id == profile.id,
                )
            )
        ).scalar_one()
        linked = await template_repo.profile_is_associated(
            db, template.id, profile.id
        )

        template_canonical = (
            template.name == CANONICAL_TEMPLATE["name"]
            and template.description == CANONICAL_TEMPLATE["description"]
            and template.configuration == CANONICAL_TEMPLATE["configuration"]
            and template.status == CANONICAL_TEMPLATE["status"]
        )
        profile_canonical = (
            profile.name == CANONICAL_TECHNOLOGY_PROFILE["name"]
            and profile.description == CANONICAL_TECHNOLOGY_PROFILE["description"]
            and profile.configuration == CANONICAL_TECHNOLOGY_PROFILE["configuration"]
            and profile.status == CANONICAL_TECHNOLOGY_PROFILE["status"]
        )

        print("template rows:", template_rows, "(expected 1)")
        print(
            "template:",
            template.id,
            "| code:",
            template.code,
            "| version:",
            template.version,
            "| status:",
            template.status,
            "| ACTIVE?",
            template.status == "ACTIVE",
            "| canonical match?",
            template_canonical,
        )
        print("template configuration:", template.configuration)
        print("profile rows:", profile_rows, "(expected 1)")
        print(
            "profile:",
            profile.id,
            "| code:",
            profile.code,
            "| version:",
            profile.version,
            "| status:",
            profile.status,
            "| ACTIVE?",
            profile.status == "ACTIVE",
            "| canonical match?",
            profile_canonical,
        )
        print("profile configuration:", profile.configuration)
        print(
            "association rows:",
            association_rows,
            "(expected 1)",
            "| linked:",
            linked,
        )


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
