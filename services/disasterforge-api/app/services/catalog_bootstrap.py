"""Explicit, idempotent bootstrap for the canonical global application catalog.

The Alembic migration creates the application_templates, technology_profiles
and application_template_profiles schema but intentionally ships empty
catalogs. This module is the single application-level definition of the
canonical catalog records and the supported way to materialize them.

Contract:
  * Explicit: nothing runs on application startup; this must be invoked
    deliberately (see scripts/seed_application_definitions.py).
  * Reusable: bootstrap_canonical_catalog(db) is a plain async function
    taking an AsyncSession, callable from scripts, admin jobs or tests.
  * Idempotent: records are resolved with the service's own identity rule
    (code + version) and reused when they already match the canonical
    definition; the association is created only when missing. Re-running
    never creates duplicates and never modifies existing rows.
  * Conflict-safe: an existing record with the canonical identity but any
    materially different field raises CatalogBootstrapConflictError. All
    conflict checks are read-only and complete BEFORE any write, so a
    conflicting catalog fails with zero side effects.
  * Service-authoritative: creations go through template_profile_service
    (status, configuration and duplicate validation stay in the domain
    service) and the pairing is validated exclusively by
    template_profile_service.associate_profile_with_template.
  * Global: no project, plan, application-generation or user data is read
    or written; no authentication, no secrets, no schema changes.

Transaction behavior follows the existing service architecture: repositories
flush only and each TemplateProfileService write method commits its own
operation. This bootstrap therefore performs sequential service calls and
deliberately does not wrap them in an outer transaction (an outer
transaction around committing service calls would create nested commits and
break rollback). Every expected failure (a conflict) happens in the
read-only phase before any write; an unexpected mid-write failure leaves
already-created canonical rows that the next run reuses, so the operation
converges to the same final state.
"""

from dataclasses import dataclass
from typing import Any, Dict, Union

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.template import ApplicationTemplate, TechnologyProfile
from app.repositories.template import (
    ApplicationTemplateRepository,
    TechnologyProfileRepository,
)
from app.services.template import (
    TemplateCodeVersionExistsError,
    TechnologyProfileCodeVersionExistsError,
    template_profile_service,
)

CANONICAL_TEMPLATE: Dict[str, Any] = {
    "code": "disaster-response-web",
    "name": "Disaster Response Web",
    "version": "1.0",
    "description": "Reusable disaster response web archetype.",
    "configuration": {"structure": {"layers": ["web", "api", "data"]}},
    "status": "ACTIVE",
}

CANONICAL_TECHNOLOGY_PROFILE: Dict[str, Any] = {
    "code": "react-fastapi-postgresql",
    "name": "React / FastAPI / PostgreSQL",
    "version": "1.0",
    "description": "Standard web stack.",
    "configuration": {
        "frontend": "React/TypeScript",
        "backend": "FastAPI/Python",
        "database": "PostgreSQL",
        "api": "REST",
    },
    "status": "ACTIVE",
}


class CatalogBootstrapConflictError(ValueError):
    """Raised when an existing catalog record matches the canonical identity
    (code + version) but materially differs from the canonical definition."""


@dataclass(frozen=True)
class CatalogBootstrapResult:
    """Outcome of one bootstrap run: the resolved records plus which steps
    created something new (False means existing state was reused)."""

    template: ApplicationTemplate
    technology_profile: TechnologyProfile
    template_created: bool
    technology_profile_created: bool
    association_created: bool


def _verify_canonical(
    record: Union[ApplicationTemplate, TechnologyProfile],
    canonical: Dict[str, Any],
    *,
    label: str,
) -> None:
    """Raise CatalogBootstrapConflictError when any canonical field differs.

    The caller has already matched the service's identity rule (code +
    version); every other canonical field is then compared so an existing
    record is never silently overwritten.
    """
    mismatches = []
    for field, expected in canonical.items():
        actual = getattr(record, field)
        if actual != expected:
            mismatches.append(f"{field}: existing={actual!r} canonical={expected!r}")
    if mismatches:
        raise CatalogBootstrapConflictError(
            f"{label} '{canonical['code']}' version {canonical['version']} "
            f"already exists but conflicts with the canonical definition "
            f"({'; '.join(mismatches)}); refusing to overwrite existing "
            f"catalog data."
        )


async def bootstrap_canonical_catalog(db: AsyncSession) -> CatalogBootstrapResult:
    """Materialize the canonical application catalog (idempotent).

    Creates the canonical ApplicationTemplate and TechnologyProfile and
    associates them when missing; reuses them unchanged when they already
    match the canonical definitions; raises CatalogBootstrapConflictError
    (before any write) when they exist but differ.
    """
    template_repo = ApplicationTemplateRepository()
    profile_repo = TechnologyProfileRepository()

    template = await template_repo.get_by_code_version(
        db, CANONICAL_TEMPLATE["code"], CANONICAL_TEMPLATE["version"]
    )
    if template is not None:
        _verify_canonical(template, CANONICAL_TEMPLATE, label="Application template")

    profile = await profile_repo.get_by_code_version(
        db,
        CANONICAL_TECHNOLOGY_PROFILE["code"],
        CANONICAL_TECHNOLOGY_PROFILE["version"],
    )
    if profile is not None:
        _verify_canonical(
            profile, CANONICAL_TECHNOLOGY_PROFILE, label="Technology profile"
        )

    template_created = False
    if template is None:
        try:
            template = await template_profile_service.create_template(
                db=db, **CANONICAL_TEMPLATE
            )
            template_created = True
        except TemplateCodeVersionExistsError:
            template = await template_repo.get_by_code_version(
                db, CANONICAL_TEMPLATE["code"], CANONICAL_TEMPLATE["version"]
            )
            if template is None:
                raise
            _verify_canonical(
                template, CANONICAL_TEMPLATE, label="Application template"
            )

    profile_created = False
    if profile is None:
        try:
            profile = await template_profile_service.create_technology_profile(
                db=db, **CANONICAL_TECHNOLOGY_PROFILE
            )
            profile_created = True
        except TechnologyProfileCodeVersionExistsError:
            profile = await profile_repo.get_by_code_version(
                db,
                CANONICAL_TECHNOLOGY_PROFILE["code"],
                CANONICAL_TECHNOLOGY_PROFILE["version"],
            )
            if profile is None:
                raise
            _verify_canonical(
                profile, CANONICAL_TECHNOLOGY_PROFILE, label="Technology profile"
            )

    association_created = False
    linked = await template_repo.profile_is_associated(db, template.id, profile.id)
    if not linked:
        await template_profile_service.associate_profile_with_template(
            db=db, template_id=template.id, profile_id=profile.id
        )
        association_created = True

    return CatalogBootstrapResult(
        template=template,
        technology_profile=profile,
        template_created=template_created,
        technology_profile_created=profile_created,
        association_created=association_created,
    )
