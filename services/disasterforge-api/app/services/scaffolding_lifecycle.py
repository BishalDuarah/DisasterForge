"""
Sprint 5.5E — Scaffolding Lifecycle + Artifact Persistence service.

Orchestrates the deterministic ``ScaffoldingEngine`` against an audited
``ApplicationGeneration`` record and persists the outcome.

The service exposes two entry points:

  * ``scaffold_generation`` — persist the artifacts of an **existing**
    ``GENERATED`` generation that has already passed the Sprint 5.4C
    readiness gate. The generation record is read-only; its status never
    changes here.
  * ``generate`` — a full pipeline that starts a ``RUNNING`` generation,
    validates the specification (Sprint 5.4A, reused verbatim), scaffolds the
    workspace, and atomically flips the generation to ``GENERATED`` while
    persisting its modules and artifact records in a single transaction. Any
    failure before that final commit leaves the generation ``FAILED`` with a
    scrubbed, secret-free error message.

Atomicity contract:

  * Filesystem writes (``SafeFileWriter``) happen BEFORE any database writes
    for the generation outcome. Files are never deleted as rollback
    compensation.
  * Everything that claims success (status ``GENERATED`` + specification +
    modules + artifacts) is committed in ONE database transaction.
  * If that transaction fails, the session is rolled back and the generation
    is recorded as ``FAILED``.

This service performs NO LLM calls, NO subprocesses, NO package installation,
NO network access, and NO code execution. It only orchestrates existing,
deterministic components.

Out of scope: REST endpoints, frameworks, and anything belonging to
Sprint 5.5F.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.application_generation import ApplicationGeneration
from app.repositories.application import ApplicationRepository
from app.repositories.application_generation import ApplicationGenerationRepository
from app.repositories.plan import PlanRepository
from app.schemas.generation_specification import GenerationSpecification
from app.services.application import ApplicationService
from app.services.application_generation import ApplicationGenerationService
from app.services.scaffolding.engine import ScaffoldingEngine, ScaffoldingResult
from app.services.scaffolding.filesystem import GeneratedFile


# =====================================================================
# Errors
# =====================================================================

class ScaffoldingLifecycleError(ValueError):
    """Base error for the scaffolding lifecycle service."""


class GenerationNotReadyError(ScaffoldingLifecycleError):
    """Raised when the existing readiness gate reports NOT READY.

    Nothing is scaffolded and no database rows are written when this is
    raised. The deterministic, readable errors are preserved on ``errors``.
    """

    def __init__(self, errors: Sequence[str] = ()) -> None:
        self.errors: Tuple[str, ...] = tuple(errors or ())
        detail = "; ".join(self.errors) if self.errors else "unknown reason."
        super().__init__(f"Generation is not ready for scaffolding: {detail}")


class GenerationSpecificationUnacceptableError(ScaffoldingLifecycleError):
    """Raised when the specification fails semantic validation (5.4A)."""

    def __init__(self, errors: Sequence[str] = ()) -> None:
        self.errors: Tuple[str, ...] = tuple(errors or ())
        super().__init__(
            "Generation specification failed semantic validation: "
            + "; ".join(self.errors)
            if self.errors
            else "Generation specification failed semantic validation."
        )


# =====================================================================
# Result types
# =====================================================================

@dataclass(frozen=True)
class PersistedArtifactRecord:
    """Deterministic record of a single persisted generated artifact."""

    path: str
    size: int
    sha256: str
    artifact_type: Optional[str] = None
    module_code: Optional[str] = None
    source_task_code: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "size": self.size,
            "sha256": self.sha256,
            "artifact_type": self.artifact_type,
            "module_code": self.module_code,
            "source_task_code": self.source_task_code,
        }


@dataclass(frozen=True)
class ScaffoldingLifecycleResult:
    """Deterministic outcome of a scaffolding lifecycle run.

    Only deterministic information is included: no timestamps, no absolute
    host paths, no database live objects. ``project_id`` / ``generation_id`` /
    ``application_id`` are included as plain UUID strings.
    """

    generation_status: str
    project_id: str
    generation_id: str
    application_id: str
    workspace: str = "."
    artifacts: Tuple[PersistedArtifactRecord, ...] = ()

    def as_dict(self) -> Dict[str, Any]:
        return {
            "project_id": self.project_id,
            "generation_id": self.generation_id,
            "application_id": self.application_id,
            "generation_status": self.generation_status,
            "workspace": self.workspace,
            "artifacts": [a.as_dict() for a in self.artifacts],
        }


# =====================================================================
# ScaffoldingLifecycleService
# =====================================================================

class ScaffoldingLifecycleService:
    """
    Orchestrates the deterministic scaffolding engine with the audited
    generation lifecycle.
    """

    def __init__(
        self,
        *,
        gen_service: Optional[ApplicationGenerationService] = None,
        app_service: Optional[ApplicationService] = None,
    ) -> None:
        self.gen_service = gen_service or ApplicationGenerationService()
        self.app_service = app_service or ApplicationService()
        self.app_repo = ApplicationRepository()
        self.gen_repo = ApplicationGenerationRepository()
        self.plan_repo = PlanRepository()

    # =================================================================
    # Entry point 1: scaffold an existing, READY generation (read-only gen)
    # =================================================================

    async def scaffold_generation(
        self,
        db: AsyncSession,
        *,
        project_id: uuid.UUID,
        generation_id: uuid.UUID,
        workspace_root: Path | str,
        engine: ScaffoldingEngine,
    ) -> ScaffoldingLifecycleResult:
        """Persist the artifacts of an existing GENERATED generation.

        The exact Sprint 5.4C readiness gate runs first. If the gate reports
        NOT READY, ``GenerationNotReadyError`` is raised and NO files are
        scaffolded and NO database rows are written. The generation's own
        status is never changed by this entry point.
        """
        readiness = await self.gen_service.check_generation_readiness(
            db, project_id, generation_id
        )
        if not readiness.valid:
            raise GenerationNotReadyError(readiness.errors)

        generation = await self.gen_service.get_generation(
            db, project_id, generation_id
        )
        spec = await self.gen_service.get_specification(
            db, project_id, generation_id
        )

        application = await self._ensure_application(
            db, project_id, generation, spec
        )

        scaffold_result = engine.scaffold(spec, workspace_root)

        records = await self._persist_scaffolding(
            db,
            generation=generation,
            project_id=project_id,
            application_id=application.id,
            spec=spec,
            files=scaffold_result.files,
        )
        await db.commit()

        return self._build_result(
            generation=generation,
            project_id=project_id,
            application_id=application.id,
            scaffold_result=scaffold_result,
            records=records,
        )

    # =================================================================
    # Entry point 2: full pipeline from RUNNING to GENERATED
    # =================================================================

    async def generate(
        self,
        db: AsyncSession,
        *,
        project_id: uuid.UUID,
        generation_id: Optional[uuid.UUID] = None,
        specification: GenerationSpecification | Dict[str, Any],
        workspace_root: Path | str,
        engine: ScaffoldingEngine,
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
        latency_ms: Optional[int] = None,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        total_tokens: Optional[int] = None,
    ) -> ScaffoldingLifecycleResult:
        """Run the full scaffolding lifecycle for a fresh generation.

        Pipeline (nothing happens before the RUNNING record is committed):
          1. Persist a RUNNING generation record (committed).
          2. Coerce + re-run the existing Sprint 5.4A semantic validation.
             A not-valid specification records FAILED and is rejected.
          3. Resolve (create/share) the owning Application.
          4. Scaffold the workspace through the deterministic engine.
          5. In ONE transaction: set GENERATED + persisted specification +
             modules + artifacts, then commit.

        Any failure between 1 and 5 records the generation as FAILED with a
        safe, scrubbed error message and re-raises the original exception.

        When ``input_snapshot`` is omitted, a minimal deterministic snapshot
        is derived from the generation's own source IDs (project, plan,
        template, profile). It is JSON-serializable and secret-free.
        """
        if input_snapshot is None:
            input_snapshot = {
                "project": {"project_id": str(project_id)},
                "requirements": [],
                "architecture": {},
                "project_plan": {"plan_id": str(source_plan_id)},
                "template": {"template_id": str(template_id)},
                "technology_profile": {
                    "technology_profile_id": str(technology_profile_id)
                },
            }

        generation = await self.gen_service.start_generation(
            db=db,
            project_id=project_id,
            generation_id=generation_id,
            source_plan_id=source_plan_id,
            template_id=template_id,
            technology_profile_id=technology_profile_id,
            agent_type=agent_type,
            agent_version=agent_version,
            prompt_version=prompt_version,
            provider=provider,
            model=model,
            user_request=user_request,
            input_snapshot=input_snapshot,
            created_by=created_by,
        )
        generation_id = generation.id

        try:
            spec_dict = self.gen_service.coerce_specification(specification)
            spec = GenerationSpecification.model_validate(spec_dict)

            validation = await self.gen_service.validate_specification(
                db,
                project_id,
                spec,
                plan_id=generation.source_plan_id,
                template_id=generation.template_id,
                technology_profile_id=generation.technology_profile_id,
            )
            if not validation.valid:
                raise GenerationSpecificationUnacceptableError(validation.errors)

            application = await self._ensure_application(
                db, project_id, generation, spec
            )

            scaffold_result = engine.scaffold(spec, workspace_root)

            # Single atomic transaction: GENERATED + spec + modules + artifacts.
            await self.gen_repo.update(
                db,
                generation,
                status="GENERATED",
                specification=spec_dict,
                completed_at=datetime.now(timezone.utc),
                latency_ms=latency_ms,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
            )
            records = await self._persist_scaffolding(
                db,
                generation=generation,
                project_id=project_id,
                application_id=application.id,
                spec=spec,
                files=scaffold_result.files,
            )
            await db.commit()
            await db.refresh(generation)

            return self._build_result(
                generation=generation,
                project_id=project_id,
                application_id=application.id,
                scaffold_result=scaffold_result,
                records=records,
            )
        except Exception as exc:
            await db.rollback()
            await self.gen_service.fail_generation_from_exception(
                db,
                project_id=project_id,
                generation_id=generation_id,
                exc=exc,
            )
            raise

    # =================================================================
    # Application resolution
    # =================================================================

    async def _ensure_application(
        self,
        db: AsyncSession,
        project_id: uuid.UUID,
        generation: ApplicationGeneration,
        spec: GenerationSpecification,
    ):
        """Return the owning Application for a generation.

        The Application is shared when an application already derives from the
        same source plan; otherwise exactly one new Application is created and
        associated with the generation's selected template and technology
        profile via the existing ``ApplicationService`` contract.
        """
        existing = await self.app_repo.get_by_source_plan(
            db, project_id, generation.source_plan_id
        )
        if existing is not None:
            return existing

        app_meta = spec.application
        name = (
            app_meta.name.strip()
            if app_meta is not None and app_meta.name
            else f"Application {generation.source_plan_id}"
        )
        description = (
            app_meta.description.strip()
            if app_meta is not None and app_meta.description
            else None
        )

        application = await self.app_service.create_application(
            db=db,
            project_id=project_id,
            source_plan_id=generation.source_plan_id,
            name=name,
            description=description,
            created_by=generation.created_by,
        )
        if generation.template_id is not None and (
            generation.technology_profile_id is not None
        ):
            application = await self.app_service.associate_application_definition(
                db=db,
                project_id=project_id,
                application_id=application.id,
                template_id=generation.template_id,
                technology_profile_id=generation.technology_profile_id,
            )
        return application

    # =================================================================
    # Artifact persistence (caller owns the transaction)
    # =================================================================

    async def _persist_scaffolding(
        self,
        db: AsyncSession,
        *,
        generation: ApplicationGeneration,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
        spec: GenerationSpecification,
        files: Sequence[GeneratedFile],
    ) -> Tuple[PersistedArtifactRecord, ...]:
        """Persist modules and generated-artifact records (no commit).

        Modules come ONLY from ``spec.modules`` (never inferred from directory
        names). Traceability is resolved deterministically: the first task code
        declared by the module/artifact that actually exists in the generation
        source plan. Unmatched generated files (e.g. dependency manifests) are
        persisted without module or task provenance.
        """
        task_id_by_code: Dict[str, uuid.UUID] = {}
        source_tasks = await self.plan_repo.list_tasks_by_plan(
            db, generation.source_plan_id
        )
        for task in source_tasks:
            task_id_by_code[task.task_code] = task.id

        # Modules come ONLY from spec.modules. When a generation scaffolds an
        # application shared through a later run, modules already present for
        # the application are reused (never duplicated) because
        # (application_id, module_code) is unique.
        module_id_by_code: Dict[str, uuid.UUID] = {}
        existing_modules = await self.app_repo.list_modules_by_application(
            db, application_id
        )
        for mod in existing_modules:
            module_id_by_code[mod.module_code] = mod.id

        for module in spec.modules:
            existing_id = module_id_by_code.get(module.code)
            if existing_id is not None:
                continue
            source_task_id = self._resolve_task_id(
                task_id_by_code, module.traceability
            )
            mod = await self.app_repo.create_module(
                db=db,
                application_id=application_id,
                module_code=module.code,
                name=module.name,
                description=module.description,
                module_type=module.module_type,
                source_task_id=source_task_id,
            )
            module_id_by_code[module.code] = mod.id

        artifact_by_path: Dict[str, Any] = {}
        for artifact in spec.artifacts:
            logical = artifact.path.replace("\\", "/").rstrip("/")
            artifact_by_path.setdefault(logical, artifact)

        records: list[PersistedArtifactRecord] = []
        for file in files:
            logical = file.path.replace("\\", "/").rstrip("/")
            artifact_spec = artifact_by_path.get(logical)

            module_id = None
            module_code = None
            source_task_id = None
            source_task_code = None
            artifact_type = None
            if artifact_spec is not None:
                artifact_type = artifact_spec.artifact_type
                module_code = artifact_spec.module_code
                if module_code is not None:
                    module_id = module_id_by_code.get(module_code)
                source_task_code, source_task_id = self._resolve_task(
                    task_id_by_code, artifact_spec.traceability
                )

            await self.app_repo.create_artifact(
                db=db,
                application_id=application_id,
                generation_id=generation.id,
                artifact_path=file.path,
                module_id=module_id,
                source_task_id=source_task_id,
                artifact_type=artifact_type,
                status="GENERATED",
                size=file.size,
                sha256=file.content_hash,
            )
            records.append(
                PersistedArtifactRecord(
                    path=file.path,
                    size=file.size,
                    sha256=file.content_hash,
                    artifact_type=artifact_type,
                    module_code=module_code,
                    source_task_code=source_task_code,
                )
            )

        return tuple(records)

    @staticmethod
    def _resolve_task_id(
        task_id_by_code: Dict[str, uuid.UUID],
        traceability: Any,
    ) -> Optional[uuid.UUID]:
        task_code, task_id = ScaffoldingLifecycleService._resolve_task(
            task_id_by_code, traceability
        )
        return task_id

    @staticmethod
    def _resolve_task(
        task_id_by_code: Dict[str, uuid.UUID],
        traceability: Any,
    ) -> Tuple[Optional[str], Optional[uuid.UUID]]:
        """Resolve the first declared task code that exists in the source plan.

        Returns (task_code, task_id) or (None, None) when no task code is
        declared or none resolves. Deterministic: declaration order is used.
        """
        codes = []
        if traceability is not None and traceability.task_codes:
            codes = list(traceability.task_codes)
        for code in codes:
            task_id = task_id_by_code.get(code)
            if task_id is not None:
                return code, task_id
        return None, None

    # =================================================================
    # Result building
    # =================================================================

    @staticmethod
    def _build_result(
        *,
        generation: ApplicationGeneration,
        project_id: uuid.UUID,
        application_id: uuid.UUID,
        scaffold_result: ScaffoldingResult,
        records: Sequence[PersistedArtifactRecord],
    ) -> ScaffoldingLifecycleResult:
        return ScaffoldingLifecycleResult(
            generation_status=generation.status,
            project_id=str(project_id),
            generation_id=str(generation.id),
            application_id=str(application_id),
            workspace=scaffold_result.workspace,
            artifacts=tuple(records),
        )


# =====================================================================
# Module-level singleton + convenience wrapper
# =====================================================================

scaffolding_lifecycle_service = ScaffoldingLifecycleService()


async def scaffold_generation(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    generation_id: uuid.UUID,
    workspace_root: Path | str,
    engine: ScaffoldingEngine,
) -> ScaffoldingLifecycleResult:
    """Module-level convenience wrapper over the singleton service."""
    return await scaffolding_lifecycle_service.scaffold_generation(
        db,
        project_id=project_id,
        generation_id=generation_id,
        workspace_root=workspace_root,
        engine=engine,
    )


async def generate(
    db: AsyncSession,
    *,
    project_id: uuid.UUID,
    specification: GenerationSpecification | Dict[str, Any],
    workspace_root: Path | str,
    engine: ScaffoldingEngine,
    **kwargs: Any,
) -> ScaffoldingLifecycleResult:
    """Module-level convenience wrapper over the singleton service."""
    return await scaffolding_lifecycle_service.generate(
        db,
        project_id=project_id,
        specification=specification,
        workspace_root=workspace_root,
        engine=engine,
        **kwargs,
    )