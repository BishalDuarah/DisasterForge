"""
Sprint 5.3D — Application Generation service.

Domain-safe lifecycle entry points for ``ApplicationGeneration`` persistence.

The service owns business rules that the repository deliberately lacks:
  - the owning project must exist,
  - the source ProjectPlan must exist, belong to the project, and be APPROVED,
  - the template and technology profile must exist and be ACTIVE,
  - the input snapshot must be a deterministic, JSON-serializable, secret-free
    snapshot (never live ORM objects),
  - the persisted specification must round-trip through
    ``GenerationSpecification.model_validate``,
  - lifecycle status transitions follow  RUNNING -> GENERATED / FAILED  only,
    and terminal records are immutable,
  - error messages / specifications must never persist secrets, stack traces,
    authorization headers, or raw provider internals.

This service creates NO ``Application`` records. It only persists the auditable
generation attempt. No REST, no filesystem, no scaffolding.
"""
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.application_generation import ApplicationGeneration
from app.models.project import Project
from app.models.plan import ProjectPlan
from app.models.architecture import Architecture
from app.models.template import ApplicationTemplate, TechnologyProfile
from app.repositories.application_generation import (
    ApplicationGenerationRepository,
)
from app.repositories.architecture import ArchitectureRepository
from app.repositories.plan import PlanRepository
from app.schemas.generation_specification import (
    GenerationSpecification,
    GenerationSpecificationError,
)
from app.services.application import (
    ProjectNotFoundError,
    ApplicationTemplateUnavailableError,
    TechnologyProfileUnavailableError,
)
from app.services.template import (
    TemplateNotFoundError,
    TechnologyProfileNotFoundError,
    _contains_secret,
)
from app.repositories.project import ProjectRepository
from app.repositories.template import (
    ApplicationTemplateRepository,
    TechnologyProfileRepository,
)
from app.services.generation_validator import (
    ValidationResult,
    build_validation_context,
    generation_specification_validator,
    validate_specification_against_database,
)


class SourcePlanNotFoundError(ValueError):
    """Raised when the source ProjectPlan is not found in this project."""
    pass


class SourcePlanNotApprovedError(ValueError):
    """Raised when the source ProjectPlan is not APPROVED."""
    pass


class GenerationNotFoundError(ValueError):
    """Raised when a project-scoped generation record does not exist."""
    pass


class GenerationStatusTransitionError(ValueError):
    """Raised when a lifecycle transition is not allowed."""
    pass


class GenerationSnapshotUnsafeError(ValueError):
    """Raised when an input snapshot is not a safe deterministic structure."""
    pass


class GenerationSpecificationInvalidError(ValueError):
    """Raised when a specification cannot be validated or serialized safely."""
    pass


class GenerationNotEligibleError(ValueError):
    """Raised when a generation record is not in a validable state."""
    pass


class GenerationUnsafeErrorMessageError(ValueError):
    """Raised when a failure message could leak secrets or internals."""
    pass


# Required top-level keys of an input snapshot (the Sprint 5.3B source context).
_SNAPSHOT_REQUIRED_KEYS = frozenset({
    "project",
    "requirements",
    "architecture",
    "project_plan",
    "template",
    "technology_profile",
})

# Patterns that indicate a raw credential payload (not just prose) in a string.
_SECRET_VALUE_PROVIDERS = (
    re.compile(
        r"(?i)(?:api[_-]?key|api_secret|secret|password|passwd|passphrase|"
        r"access[_-]?token|refresh[_-]?token|auth[_-]?token|private[_-]?key"
        r"|credential)\s*[=:]\s*\S+"
    ),
    re.compile(r"(?i)authorization\s*:\s*\S+"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-+/=]+"),
    re.compile(r"\bsk-[A-Za-z0-9]{8,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
)

_TRACEBACK_RE = re.compile(
    r"(?:Traceback \(most recent call last\)|File \"[^\"]+\", line \d+)"
)


class _PersistedValidationSource(NamedTuple):
    """Authoritative, pinned source objects for persisted-generation
    validation, plus any guard errors discovered while loading them."""
    plan: Optional[ProjectPlan] = None
    architecture: Optional[Architecture] = None
    template: Optional[ApplicationTemplate] = None
    profile: Optional[TechnologyProfile] = None
    guard_errors: Tuple[str, ...] = ()


class ApplicationGenerationService:
    """
    Domain-safe persistence boundary for the generation specification agent
    output (Sprint 5.3B).
    """

    def __init__(self) -> None:
        self.gen_repo = ApplicationGenerationRepository()
        self.project_repo = ProjectRepository()
        self.plan_repo = PlanRepository()
        self.architecture_repo = ArchitectureRepository()
        self.template_repo = ApplicationTemplateRepository()
        self.profile_repo = TechnologyProfileRepository()

    # =================================================================
    # Start generation
    # =================================================================

    async def start_generation(
        self,
        db: AsyncSession,
        *,
        project_id: uuid.UUID,
        generation_id: Optional[uuid.UUID] = None,
        source_plan_id: uuid.UUID,
        template_id: uuid.UUID,
        technology_profile_id: uuid.UUID,
        agent_type: str,
        agent_version: str,
        prompt_version: str,
        provider: str,
        model: str,
        user_request: str = "",
        input_snapshot: Optional[Dict[str, Any]] = None,
        created_by: Optional[uuid.UUID] = None,
    ) -> ApplicationGeneration:
        """
        Begin a generation attempt by persisting a RUNNING record.

        Validates before persisting anything (no orphan records on failure):
          1. the owning project exists,
          2. the source ProjectPlan exists and belongs to this project,
          3. the source ProjectPlan is APPROVED,
          4. the template and technology profile exist and are ACTIVE,
          5. the input snapshot is a safe, deterministic, secret-free JSON object.
        """
        # 1. Project
        project = await self.project_repo.get_by_id(db, project_id)
        if project is None:
            raise ProjectNotFoundError("Project not found.")

        # 2-3. Source plan must exist, belong to this project, be APPROVED
        plan = await db.get(ProjectPlan, source_plan_id)
        if plan is None:
            raise SourcePlanNotFoundError(
                "Source project plan not found."
            )
        if plan.project_id != project_id:
            raise SourcePlanNotFoundError(
                "Source project plan does not belong to this project."
            )
        if plan.status != "APPROVED":
            raise SourcePlanNotApprovedError(
                "Generation specification requires an approved project plan."
            )

        # 4. Template + technology profile must exist and be ACTIVE
        template = await self.template_repo.get_by_id(db, template_id)
        if template is None:
            raise TemplateNotFoundError("Application template not found.")
        if template.status != "ACTIVE":
            raise ApplicationTemplateUnavailableError(
                "Application template is not available."
            )

        profile = await self.profile_repo.get_by_id(
            db, technology_profile_id
        )
        if profile is None:
            raise TechnologyProfileNotFoundError(
                "Technology profile not found."
            )
        if profile.status != "ACTIVE":
            raise TechnologyProfileUnavailableError(
                "Technology profile is not available."
            )

        # 5. Input snapshot safety (deterministic JSON, secret-free)
        snapshot = self._validate_input_snapshot(input_snapshot)

        generation = await self.gen_repo.create(
            db=db,
            id=generation_id,
            project_id=project_id,
            source_plan_id=plan.id,
            source_plan_version=plan.version,
            template_id=template.id,
            technology_profile_id=profile.id,
            agent_type=agent_type.strip(),
            agent_version=agent_version.strip(),
            prompt_version=prompt_version.strip(),
            provider=provider.strip(),
            model=model.strip(),
            user_request=(user_request or "")[:2000],
            input_snapshot=snapshot,
            created_by=created_by,
        )
        await db.commit()
        await db.refresh(generation)
        return generation

    # =================================================================
    # Complete generation
    # =================================================================

    async def complete_generation(
        self,
        db: AsyncSession,
        *,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
        specification: GenerationSpecification | Dict[str, Any],
        latency_ms: Optional[int] = None,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        total_tokens: Optional[int] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        agent_version: Optional[str] = None,
        prompt_version: Optional[str] = None,
        completed_at: Optional[datetime] = None,
    ) -> ApplicationGeneration:
        """Persist a validated specification (RUNNING -> GENERATED).

        The provided specification is re-validated through
        ``GenerationSpecification.model_validate`` on its JSON form, so only a
        fully reconstructable, secret-free specification is ever persisted.
        """
        generation = await self._require_generation(db, project_id, generation_id)
        if generation.status != "RUNNING":
            raise GenerationStatusTransitionError(
                f"Cannot complete generation in status '{generation.status}'. "
                "Only RUNNING -> GENERATED is allowed."
            )

        spec_dict = self._coerce_specification(specification)
        now = completed_at or datetime.now(timezone.utc)

        updated = await self.gen_repo.update(
            db,
            generation,
            status="GENERATED",
            specification=spec_dict,
            completed_at=now,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            provider=provider,
            model=model,
            agent_version=agent_version,
            prompt_version=prompt_version,
        )
        await db.commit()
        await db.refresh(updated)
        return updated

    # =================================================================
    # Fail generation
    # =================================================================

    async def fail_generation(
        self,
        db: AsyncSession,
        *,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
        error_code: str,
        error_message: str,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        completed_at: Optional[datetime] = None,
    ) -> ApplicationGeneration:
        """Mark a generation as failed (RUNNING -> FAILED).

        The error message must be safe: no stack traces, no secrets, no raw
        provider payloads. Unsafe messages raise
        ``GenerationUnsafeErrorMessageError`` and nothing is persisted.
        """
        generation = await self._require_generation(db, project_id, generation_id)
        if generation.status != "RUNNING":
            raise GenerationStatusTransitionError(
                f"Cannot fail generation in status '{generation.status}'. "
                "Only RUNNING -> FAILED is allowed."
            )

        message = self._validate_error_message(error_message)
        now = completed_at or datetime.now(timezone.utc)

        updated = await self.gen_repo.update(
            db,
            generation,
            status="FAILED",
            error_code=(error_code or "")[:100],
            error_message=message,
            completed_at=now,
            provider=provider,
            model=model,
        )
        await db.commit()
        await db.refresh(updated)
        return updated

    async def fail_generation_from_exception(
        self,
        db: AsyncSession,
        *,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
        exc: Exception,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        completed_at: Optional[datetime] = None,
    ) -> ApplicationGeneration:
        """Mark a generation as failed from a caught exception.

        Convenience path: derives a safe, scrubbed error message so secrets
        and stack traces never reach the persisted record.
        """
        return await self.fail_generation(
            db,
            project_id=project_id,
            generation_id=generation_id,
            error_code=exc.__class__.__name__,
            error_message=self._safe_error_message(str(exc)),
            provider=provider,
            model=model,
            completed_at=completed_at,
        )

    # =================================================================
    # Reads
    # =================================================================

    async def get_generation(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
    ) -> ApplicationGeneration:
        """Return a project-scoped generation record."""
        generation = await self._require_generation(db, project_id, generation_id)
        return generation

    async def list_generations(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        status_filter: Optional[str] = None,
    ) -> List[ApplicationGeneration]:
        """List generation records for a project, newest first."""
        return await self.gen_repo.list_by_project(
            db, project_id, status_filter=status_filter
        )

    async def get_latest_generation(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
    ) -> ApplicationGeneration | None:
        """Return the latest generation record for a project (deterministic)."""
        return await self.gen_repo.get_latest_by_project(db, project_id)

    async def get_specification(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
    ) -> GenerationSpecification:
        """Return the persisted specification of a GENERATED record as a
        validated ``GenerationSpecification``.

        Proves reconstructability: the stored JSON always round-trips through
        ``GenerationSpecification.model_validate``.
        """
        generation = await self._require_generation(db, project_id, generation_id)
        if generation.specification is None:
            raise GenerationSpecificationInvalidError(
                "This generation record has no persisted specification."
            )
        return GenerationSpecification.model_validate(generation.specification)

    # =================================================================
    # Semantic validation (Sprint 5.4A, read-only)
    # =================================================================

    async def validate_specification(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        specification: GenerationSpecification,
        *,
        plan_id: Optional[uuid.UUID] = None,
        architecture_id: Optional[uuid.UUID] = None,
        template_id: Optional[uuid.UUID] = None,
        technology_profile_id: Optional[uuid.UUID] = None,
    ) -> ValidationResult:
        """Run deterministic semantic validation against the real project
        context (Sprint 5.4A).

        This is a pure read: it loads a detached validation context and runs
        the semantic validator. It creates or modifies NO records and performs
        no scaffolding. It may be called before persisting a generation.
        """
        return await validate_specification_against_database(
            db,
            spec=specification,
            project_id=project_id,
            plan_id=plan_id,
            architecture_id=architecture_id,
            template_id=template_id,
            technology_profile_id=technology_profile_id,
        )

    def coerce_specification(
        self,
        specification: GenerationSpecification | Dict[str, Any],
    ) -> Dict[str, Any]:
        """Public, reusable form of the canonical specification coercion.

        Normalizes a ``GenerationSpecification`` or raw dict into the
        canonical, JSON-serializable, secret-free ``model_dump(mode="json")``
        form that is safe to persist. Raises
        ``GenerationSpecificationInvalidError`` when the input cannot be
        standardized.
        """
        return self._coerce_specification(specification)

    # =================================================================
    # Persisted generation validation (Sprint 5.4B, read-only)
    # =================================================================

    async def validate_persisted_generation(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
    ) -> ValidationResult:
        """Validate a persisted GENERATED generation record (Sprint 5.4B).

        Loads the project-scoped generation record, rebuilds the source
        context authoritatively from the persisted provenance IDs (never
        trusting provenance embedded in the specification), reconciles the
        specification's provenance against that authority, and runs the
        Sprint 5.4A semantic validator.

        This is a pure, read-only operation:
          - it never mutates the generation record or any source record,
          - it never commits or flushes,
          - it is deterministic: the same DB state always yields the same
            ``ValidationResult``.

        Raises:
            GenerationNotFoundError: no project-scoped record exists.
            GenerationNotEligibleError: the record is not in GENERATED status.
            GenerationSpecificationInvalidError: the persisted specification
                is not structurally reconstructable.
        """
        generation = await self._require_generation(
            db, project_id, generation_id
        )
        if generation.status != "GENERATED":
            raise GenerationNotEligibleError(
                f"Only GENERATED generation records can be validated; "
                f"record is in status '{generation.status}'."
            )

        spec = self._parse_persisted_specification(generation.specification)

        sources = await self._load_authoritative_validation_context(
            db, generation
        )
        if sources.guard_errors:
            # Guard failures are authoritative and take precedence: it is
            # not meaningful to run provenance reconciliation or semantic
            # checks against a corrupted or missing source chain.
            return ValidationResult(
                valid=False, errors=sources.guard_errors
            )

        recon_errors = self._check_persisted_provenance(
            generation, spec, sources.template, sources.profile
        )
        semantic = await validate_specification_against_database(
            db,
            spec,
            project_id,
            plan_id=generation.source_plan_id,
            architecture_id=sources.architecture.id,
            template_id=generation.template_id,
            technology_profile_id=generation.technology_profile_id,
        )

        errors = tuple(recon_errors) + semantic.errors
        return ValidationResult(
            valid=not errors,
            errors=errors,
            warnings=semantic.warnings,
        )

    def _parse_persisted_specification(
        self,
        specification: Optional[Dict[str, Any]],
    ) -> GenerationSpecification:
        if specification is None:
            raise GenerationSpecificationInvalidError(
                "This generation record has no persisted specification."
            )
        try:
            return GenerationSpecification.model_validate(specification)
        except (GenerationSpecificationError, ValidationError) as exc:
            raise GenerationSpecificationInvalidError(
                "The persisted generation specification is not structurally "
                f"valid ({exc.__class__.__name__})."
            ) from exc

    async def _load_authoritative_validation_context(
        self,
        db: AsyncSession,
        generation: ApplicationGeneration,
    ) -> _PersistedValidationSource:
        """Load the authoritative generation sources pinned by the persisted
        provenance IDs.

        Source-drift protection: each source is fetched by its persisted UUID
        (never by code+version or "latest"), so a newer plan, template, or
        profile created after the generation never replaces the pinned source.

        Guard errors are reported without leaking the cause
        (anti-enumeration).
        """
        errors: List[str] = []

        plan = await self.plan_repo.get_plan_by_id(
            db, generation.project_id, generation.source_plan_id
        )
        architecture: Optional[Architecture] = None
        if plan is None:
            errors.append(
                "The source project plan recorded on this generation is no "
                "longer available in this project."
            )
        else:
            if plan.version != generation.source_plan_version:
                errors.append(
                    "The recorded source project plan version no longer "
                    "matches the plan resolved for this generation."
                )
            if plan.status != "APPROVED":
                errors.append(
                    "The source project plan is no longer APPROVED."
                )
            architecture = await self.architecture_repo.get_by_id(
                db, generation.project_id, plan.source_architecture_id
            )
            if architecture is None:
                errors.append(
                    "The source architecture recorded on the project plan is "
                    "no longer available in this project."
                )
            else:
                if architecture.version != plan.source_architecture_version:
                    errors.append(
                        "The recorded source architecture version no longer "
                        "matches the architecture resolved for this project "
                        "plan."
                    )
                if architecture.status != "APPROVED":
                    errors.append(
                        "The source architecture is no longer APPROVED."
                    )

        template = await self.template_repo.get_by_id(
            db, generation.template_id
        )
        if template is None:
            errors.append(
                "The selected application template recorded on this "
                "generation is no longer available."
            )
        else:
            if template.status != "ACTIVE":
                errors.append(
                    "The selected application template is no longer ACTIVE."
                )

        profile = await self.profile_repo.get_by_id(
            db, generation.technology_profile_id
        )
        if profile is None:
            errors.append(
                "The selected technology profile recorded on this generation "
                "is no longer available."
            )
        else:
            if profile.status != "ACTIVE":
                errors.append(
                    "The selected technology profile is no longer ACTIVE."
                )

        return _PersistedValidationSource(
            plan=plan,
            architecture=architecture,
            template=template,
            profile=profile,
            guard_errors=tuple(errors),
        )

    @staticmethod
    def _check_persisted_provenance(
        generation: ApplicationGeneration,
        spec: GenerationSpecification,
        template: ApplicationTemplate,
        profile: TechnologyProfile,
    ) -> Tuple[str, ...]:
        """Reconcile the specification's embedded provenance against the
        persisted authority.

        The persisted provenance fields on the generation record (source
        plan id/version, template id, technology profile id) are authoritative;
        provenance embedded in the specification must match them exactly.
        Errors are produced in a fixed order: plan -> template -> profile.
        """
        errors: List[str] = []

        plan_prov = spec.project_plan_provenance
        if plan_prov is None:
            errors.append(
                "The persisted specification has no project plan provenance."
            )
        else:
            if plan_prov.project_plan_id != str(
                generation.source_plan_id
            ):
                errors.append(
                    "The persisted specification's project plan provenance "
                    "does not match the record's persisted source project "
                    "plan."
                )
            if str(plan_prov.project_plan_version).strip() != str(
                generation.source_plan_version
            ).strip():
                errors.append(
                    "The persisted specification's project plan provenance "
                    "version does not match the record's persisted source "
                    "project plan version."
                )

        tpl_prov = spec.template_provenance
        if tpl_prov is None:
            errors.append(
                "The persisted specification has no template provenance."
            )
        else:
            if tpl_prov.template_code != template.code:
                errors.append(
                    "The persisted specification's template provenance does "
                    "not match the record's persisted source application "
                    "template."
                )
            if tpl_prov.template_version != template.version:
                errors.append(
                    "The persisted specification's template provenance "
                    "version does not match the record's persisted source "
                    "application template version."
                )

        prof_prov = spec.technology_profile_provenance
        if prof_prov is None:
            errors.append(
                "The persisted specification has no technology profile "
                "provenance."
            )
        else:
            if prof_prov.technology_profile_code != profile.code:
                errors.append(
                    "The persisted specification's technology profile "
                    "provenance does not match the record's persisted source "
                    "technology profile."
                )
            if prof_prov.technology_profile_version != profile.version:
                errors.append(
                    "The persisted specification's technology profile "
                    "provenance version does not match the record's persisted "
                    "source technology profile version."
                )

        return tuple(errors)

    # =================================================================
    # Generation readiness gate (Sprint 5.4C, read-only)
    # =================================================================

    async def check_generation_readiness(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
    ) -> ValidationResult:
        """Final read-only validation gate before deterministic scaffolding.

        Answers the question: ``"Is this persisted ApplicationGeneration safe
        and valid to hand to the future deterministic scaffolder?"``

        The gate performs:
          1. Retrieval of the project-scoped generation record.
          2. Status eligibility check (only GENERATED is eligible).
          3. Specification existence check.
          4. Delegation to the existing persisted-generation validation path
             (provenance reconciliation + semantic validation).

        This method is strictly **read-only**:
          - it never mutates the generation record or any source record,
          - it never commits, flushes, or adds ORM objects,
          - it is deterministic: the same DB state always yields the same
            ``ValidationResult``.

        Infrastructure errors (generation not found, database failures) are
        raised as exceptions.  Validation failures (invalid spec, provenance
        mismatch, semantic errors) are returned as a not-ready ``ValidationResult``.

        Raises:
            GenerationNotFoundError: no project-scoped record exists.
        """
        generation = await self._require_generation(
            db, project_id, generation_id
        )

        # --- Status eligibility ---
        if generation.status == "RUNNING":
            return ValidationResult(
                valid=False,
                errors=(
                    "Generation is still in progress (status: RUNNING). "
                    "Only GENERATED records are eligible for readiness.",
                ),
            )

        if generation.status == "FAILED":
            return ValidationResult(
                valid=False,
                errors=(
                    "Generation has failed (status: FAILED). "
                    "Failed generations are not eligible for readiness.",
                ),
            )

        # --- GENERATED path: delegate to persisted validation ---
        try:
            return await self.validate_persisted_generation(
                db, project_id, generation_id
            )
        except GenerationSpecificationInvalidError as exc:
            return ValidationResult(
                valid=False,
                errors=(
                    "The persisted generation specification is invalid: "
                    + str(exc),
                ),
            )

    # =================================================================
    # Validation helpers
    # =================================================================

    async def _require_generation(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
    ) -> ApplicationGeneration:
        generation = await self.gen_repo.get_by_id(
            db, project_id, generation_id
        )
        if generation is None:
            raise GenerationNotFoundError(
                "Generation record not found in this project."
            )
        return generation

    def _validate_input_snapshot(
        self,
        snapshot: Optional[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if snapshot is None or not isinstance(snapshot, dict):
            raise GenerationSnapshotUnsafeError(
                "Input snapshot must be a JSON object (dict)."
            )
        try:
            json.dumps(snapshot)
        except (TypeError, ValueError) as exc:
            raise GenerationSnapshotUnsafeError(
                "Input snapshot must be JSON-serializable."
            ) from exc
        if _contains_secret(snapshot):
            raise GenerationSnapshotUnsafeError(
                "Input snapshot must not contain secrets such as API keys, "
                "passwords, tokens, or credentials."
            )
        missing = _SNAPSHOT_REQUIRED_KEYS - set(snapshot.keys())
        if missing:
            raise GenerationSnapshotUnsafeError(
                "Input snapshot is missing required keys: "
                + ", ".join(sorted(missing))
            )
        return snapshot

    def _coerce_specification(
        self,
        specification: GenerationSpecification | Dict[str, Any],
    ) -> Dict[str, Any]:
        if isinstance(specification, GenerationSpecification):
            spec_dict = specification.model_dump(mode="json")
        elif isinstance(specification, dict):
            spec_dict = dict(specification)
        else:
            raise GenerationSpecificationInvalidError(
                "specification must be a GenerationSpecification or a dict."
            )

        # Must be serializable, must contain no secrets, and must round-trip.
        try:
            json.dumps(spec_dict)
        except (TypeError, ValueError) as exc:
            raise GenerationSpecificationInvalidError(
                "specification must be JSON-serializable."
            ) from exc
        if _contains_secret(spec_dict):
            raise GenerationSpecificationInvalidError(
                "specification must not contain secrets such as API keys, "
                "passwords, tokens, or credentials."
            )
        try:
            validated = GenerationSpecification.model_validate(spec_dict)
        except (GenerationSpecificationError, ValidationError) as exc:
            raise GenerationSpecificationInvalidError(
                f"specification failed validation: {exc}"
            ) from exc
        # Persist the canonical, model-serialized form (drops provider-internal
        # extras such as ``_metadata`` and normalizes optional fields).
        return validated.model_dump(mode="json")

    def _validate_error_message(self, message: str) -> str:
        message = (message or "").strip()
        if not message:
            message = "Unknown generation failure."
        if _TRACEBACK_RE.search(message):
            raise GenerationUnsafeErrorMessageError(
                "error_message must not contain stack traces or provider "
                "internal file references."
            )
        if self._error_message_contains_secret(message):
            raise GenerationUnsafeErrorMessageError(
                "error_message must not contain API keys, passwords, tokens, "
                "credentials, or authorization headers."
            )
        if len(message) > 1000:
            message = message[:1000]
        return message

    def _safe_error_message(self, message: Optional[str]) -> str:
        """Produce a scrubbed single-line message safe for persistence."""
        if not message or not message.strip():
            return "Unknown generation failure."

        scrubbed = message
        for pattern in _SECRET_VALUE_PROVIDERS:
            scrubbed = pattern.sub("[REDACTED]", scrubbed)

        parts = [line.strip() for line in scrubbed.splitlines()]
        scrubbed = " | ".join(part for part in parts if part)

        scrubbed = re.sub(r"\s+", " ", scrubbed).strip()

        # Fall back to a generic message if redaction revealed nothing safe.
        if not scrubbed or scrubbed == "[REDACTED]":
            return "Generation failed during processing."

        return scrubbed[:1000]

    def _error_message_contains_secret(self, message: str) -> bool:
        for pattern in _SECRET_VALUE_PROVIDERS:
            if pattern.search(message):
                return True
        return False


# =====================================================================
# Module-level singleton
# =====================================================================

application_generation_service = ApplicationGenerationService()


# =====================================================================
# Module-level convenience wrapper
# =====================================================================

async def validate_persisted_generation(
    db: AsyncSession,
    project_id: uuid.UUID,
    generation_id: uuid.UUID,
) -> ValidationResult:
    """Module-level convenience wrapper over the singleton service."""
    return await application_generation_service.validate_persisted_generation(
        db, project_id=project_id, generation_id=generation_id
    )


async def check_generation_readiness(
    db: AsyncSession,
    project_id: uuid.UUID,
    generation_id: uuid.UUID,
) -> ValidationResult:
    """Module-level convenience wrapper for the generation readiness gate."""
    return await application_generation_service.check_generation_readiness(
        db, project_id=project_id, generation_id=generation_id
    )