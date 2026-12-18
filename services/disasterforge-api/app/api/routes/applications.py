"""
Sprint 6.2+6.3+6.5 — Application Generation + Read + Inspection API endpoints.

Exposes the application-generation domain through three route families:

  * **Sprint 6.2** — single authenticated generation endpoint
        POST  /projects/{project_id}/applications/generate

  * **Sprint 6.3** — four authenticated read-only endpoints
        GET   /projects/{project_id}/applications
        GET   /projects/{project_id}/applications/{application_id}
        GET   /projects/{project_id}/applications/{application_id}/generations
        GET   /projects/{project_id}/applications/{application_id}/generations/{generation_id}

  * **Sprint 6.5** — one authenticated read-only artifact inspection endpoint
        GET   /projects/{project_id}/applications/{application_id}/generations/{generation_id}/artifacts/{artifact_id}/content

Design constraints honoured here:

  * Every route is THIN: the POST delegates to the generation coordinator;
    the GETs delegate to read-only services.
  * Every route requires ``get_current_user`` + ``require_project_member``.
  * ``project_id`` comes from the URL path; ``created_by`` from the
    authenticated session; the workspace is allocated server-side and is
    never exposed in schemas or responses.
  * Error mapping is scrub-safe: exception internals, stack traces,
    filesystem paths, and secrets are never surfaced.
"""
import uuid
from typing import List, Tuple

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from ai_engine.agents.generation import (
    GenerationAgentError,
    InvalidGenerationInput,
)
from ai_engine.providers.base import LLMProviderError
from app.api.dependencies import (
    get_application_generation_coordinator,
    get_current_user,
    require_project_member,
)
from app.db.session import get_db
from app.models.project import ProjectMembership
from app.models.user import User
from app.schemas.application_generation import (
    ApplicationArtifactContentResponse,
    ApplicationGenerateResponse,
    ApplicationGenerationDetailResponse,
    ApplicationGenerationRequest,
    ApplicationGenerationSummaryResponse,
    ApplicationSummaryResponse,
)
from app.services.application import (
    ApplicationNotFoundError,
    ApplicationTemplateUnavailableError,
    ProjectNotFoundError,
    SourcePlanNotFoundError as ApplicationSourcePlanNotFoundError,
    SourcePlanNotApprovedError as ApplicationSourcePlanNotApprovedError,
    TechnologyProfileUnavailableError,
    TemplateNotFoundError as ApplicationTemplateNotFoundError,
    TechnologyProfileNotFoundError as ApplicationTechnologyProfileNotFoundError,
)
from app.services.application_generation import (
    GenerationNotFoundError,
    GenerationNotEligibleError,
    GenerationSnapshotUnsafeError,
    GenerationSpecificationInvalidError,
    GenerationStatusTransitionError,
    GenerationUnsafeErrorMessageError,
    SourcePlanNotFoundError as AppGenerationSourcePlanNotFoundError,
    SourcePlanNotApprovedError as AppGenerationSourcePlanNotApprovedError,
)
from app.services.application_generation_coordinator import (
    ApplicationGenerationCoordinator,
    ApplicationGenerationCoordinatorError,
)
from app.services.application_generation_reads import (
    application_generation_read_service,
)
from app.services.artifact_content import (
    ArtifactContentNotFoundError,
    ArtifactContentPathError,
    ArtifactContentTooLargeError,
    ArtifactContentUnsupportedError,
    application_artifact_content_service,
)
from app.services.generation_context import (
    GenerationArchitectureUnavailableError,
    GenerationContextError,
    GenerationProjectNotFoundError,
    GenerationRequirementsUnavailableError,
    GenerationSourcePlanNotApprovedError,
    GenerationSourcePlanNotFoundError,
    GenerationTechnologyProfileUnavailableError,
    GenerationTemplateUnavailableError,
)
from app.services.generation_orchestrator import GenerationValidationGateError
from app.services.scaffolding.errors import ExistingArtifactError, ScaffoldingError
from app.services.scaffolding_lifecycle import (
    GenerationNotReadyError,
    GenerationSpecificationUnacceptableError,
    ScaffoldingLifecycleError,
)
from app.services.template import (
    DefinitionUnavailableError,
    InvalidConfigurationError,
    InvalidStatusError,
    TechnologyProfileNotFoundError,
    TemplateNotFoundError,
)

router = APIRouter()


def _error_status_detail(exc: Exception) -> Tuple[int, str]:
    """Map a coordinator/pipeline exception to (status_code, safe detail).

    The mapping never surfaces ``str(exc)``: exception internals, stack traces,
    and secrets are replaced with scrub-safe, generic messages. Ordering is
    most-specific-first because mapping relies on ``isinstance`` checks.
    """
    # --- 502: coordinator / infrastructure failures ---------------------
    if isinstance(exc, ApplicationGenerationCoordinatorError):
        return status.HTTP_502_BAD_GATEWAY, "Application generation failed."

    # --- 404: not-found errors (most specific first) --------------------
    if isinstance(exc, GenerationProjectNotFoundError):
        return status.HTTP_404_NOT_FOUND, "Project not found."
    if isinstance(exc, GenerationSourcePlanNotFoundError):
        return status.HTTP_404_NOT_FOUND, "Source plan not found."
    if isinstance(exc, AppGenerationSourcePlanNotFoundError):
        return status.HTTP_404_NOT_FOUND, "Source plan not found."
    if isinstance(exc, ApplicationSourcePlanNotFoundError):
        return status.HTTP_404_NOT_FOUND, "Source plan not found."
    if isinstance(exc, (TemplateNotFoundError, ApplicationTemplateNotFoundError)):
        return status.HTTP_404_NOT_FOUND, "Application template not found."
    if isinstance(
        exc,
        (TechnologyProfileNotFoundError, ApplicationTechnologyProfileNotFoundError),
    ):
        return status.HTTP_404_NOT_FOUND, "Technology profile not found."
    if isinstance(exc, ApplicationNotFoundError):
        return status.HTTP_404_NOT_FOUND, "Application not found."
    if isinstance(exc, GenerationNotFoundError):
        return status.HTTP_404_NOT_FOUND, "Generation record not found."
    if isinstance(exc, ProjectNotFoundError):
        return status.HTTP_404_NOT_FOUND, "Project not found."

    # --- 409: availability / lifecycle conflicts ------------------------
    if isinstance(exc, GenerationSourcePlanNotApprovedError):
        return status.HTTP_409_CONFLICT, "Source plan is not approved."
    if isinstance(exc, AppGenerationSourcePlanNotApprovedError):
        return status.HTTP_409_CONFLICT, "Source plan is not approved."
    if isinstance(exc, ApplicationSourcePlanNotApprovedError):
        return status.HTTP_409_CONFLICT, "Source plan is not approved."
    if isinstance(exc, GenerationArchitectureUnavailableError):
        return status.HTTP_409_CONFLICT, "The source architecture is not available in this project."
    if isinstance(exc, GenerationRequirementsUnavailableError):
        return status.HTTP_409_CONFLICT, "No approved requirements are available in this project."
    if isinstance(exc, (GenerationTemplateUnavailableError, ApplicationTemplateUnavailableError)):
        return status.HTTP_409_CONFLICT, "The application template is not available."
    if isinstance(
        exc,
        (GenerationTechnologyProfileUnavailableError, TechnologyProfileUnavailableError),
    ):
        return status.HTTP_409_CONFLICT, "The technology profile is not available."
    if isinstance(exc, DefinitionUnavailableError):
        return status.HTTP_409_CONFLICT, "The requested definition is not available."
    if isinstance(exc, InvalidStatusError):
        return status.HTTP_409_CONFLICT, "The record status does not allow this operation."
    if isinstance(exc, GenerationStatusTransitionError):
        return status.HTTP_409_CONFLICT, "Generation status transition is not allowed."
    if isinstance(exc, GenerationNotEligibleError):
        return status.HTTP_409_CONFLICT, "Generation is not eligible for this operation."
    if isinstance(exc, ExistingArtifactError):
        return status.HTTP_409_CONFLICT, "A generated artifact destination already exists."

    # --- 400: domain preconditions / scaffolding / invalid input --------
    if isinstance(exc, GenerationContextError):
        return status.HTTP_400_BAD_REQUEST, "Generation context could not be assembled."
    if isinstance(exc, GenerationValidationGateError):
        return status.HTTP_400_BAD_REQUEST, "Generation specification did not pass validation."
    if isinstance(exc, GenerationSpecificationUnacceptableError):
        return status.HTTP_400_BAD_REQUEST, "Generation specification failed semantic validation."
    if isinstance(exc, GenerationNotReadyError):
        return status.HTTP_400_BAD_REQUEST, "Generation is not ready for scaffolding."
    if isinstance(exc, GenerationSpecificationInvalidError):
        return status.HTTP_400_BAD_REQUEST, "Generation specification is invalid."
    if isinstance(exc, GenerationSnapshotUnsafeError):
        return status.HTTP_400_BAD_REQUEST, "Generation input snapshot is unsafe."
    if isinstance(exc, GenerationUnsafeErrorMessageError):
        return status.HTTP_400_BAD_REQUEST, "Generation failure message is unsafe."
    if isinstance(exc, ScaffoldingLifecycleError):
        return status.HTTP_400_BAD_REQUEST, "Scaffolding lifecycle failed."
    if isinstance(exc, ScaffoldingError):
        return status.HTTP_400_BAD_REQUEST, "Scaffolding failed."
    if isinstance(exc, InvalidConfigurationError):
        return status.HTTP_400_BAD_REQUEST, "The configuration is invalid."
    if isinstance(exc, InvalidGenerationInput):
        return status.HTTP_400_BAD_REQUEST, "Generation input is invalid."

    # --- 502: agent / provider / generic infrastructure failures --------
    if isinstance(exc, LLMProviderError):
        return status.HTTP_502_BAD_GATEWAY, "Application generation failed."
    if isinstance(exc, GenerationAgentError):
        return status.HTTP_502_BAD_GATEWAY, "Application generation failed."

    # --- safe fallbacks -------------------------------------------------
    if isinstance(exc, ValueError):
        return status.HTTP_400_BAD_REQUEST, "Application generation failed."
    return status.HTTP_502_BAD_GATEWAY, "Application generation failed."


@router.post(
    "/{project_id}/applications/generate",
    response_model=ApplicationGenerateResponse,
)
async def generate_application(
    project_id: uuid.UUID,
    req_in: ApplicationGenerationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member),
    coordinator: ApplicationGenerationCoordinator = Depends(
        get_application_generation_coordinator
    ),
):
    """POST /api/v1/projects/{project_id}/applications/generate

    Triggers a full, orchestrated application generation for the project using
    the selected approved source plan, application template, and technology
    profile. Thin HTTP adapter over ``ApplicationGenerationCoordinator``.
    """
    try:
        return await coordinator.generate(
            db,
            project_id=project_id,
            request=req_in,
            created_by=current_user.id,
        )
    except HTTPException:
        raise
    except Exception as exc:
        status_code_value, detail = _error_status_detail(exc)
        raise HTTPException(
            status_code=status_code_value,
            detail=detail,
        ) from exc


# =====================================================================
# Sprint 6.3 — read-only application / generation endpoints
#
# Read APIs only. These routes NEVER write, never touch the filesystem,
# never expose artifact contents, and never expose workspace placement.
# Scaffolding evaluation is non-persisted, so it is neither exposed nor
# recomputed by any of these endpoints (see read service for the contract).
# =====================================================================

APPLICATION_NOT_FOUND = "Application not found."
GENERATION_NOT_FOUND = "Generation record not found."


@router.get(
    "/{project_id}/applications",
    response_model=List[ApplicationSummaryResponse],
)
async def list_project_applications(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member),
):
    """GET /api/v1/projects/{project_id}/applications

    Lists the applications belonging to the project (newest first; stable
    ordering). Project-scoped, read-only.
    """
    return await application_generation_read_service.list_applications(db, project_id)


@router.get(
    "/{project_id}/applications/{application_id}",
    response_model=ApplicationSummaryResponse,
)
async def get_project_application(
    project_id: uuid.UUID,
    application_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member),
):
    """GET /api/v1/projects/{project_id}/applications/{application_id}

    Returns a single persisted application, project-scoped. An application
    that exists globally but belongs to another project is indistinguishable
    from a missing one (404). No filesystem access.
    """
    application = await application_generation_read_service.get_application(
        db, project_id, application_id
    )
    if application is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=APPLICATION_NOT_FOUND,
        )
    return application


@router.get(
    "/{project_id}/applications/{application_id}/generations",
    response_model=List[ApplicationGenerationSummaryResponse],
)
async def list_application_generations(
    project_id: uuid.UUID,
    application_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member),
):
    """GET /api/v1/projects/{project_id}/applications/{application_id}/generations

    Lists persisted generation audit records for the application (newest
    first; stable ordering). Returns 404 when the application does not exist
    within the project scope.
    """
    generations = await application_generation_read_service.list_generations(
        db, project_id, application_id
    )
    if generations is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=APPLICATION_NOT_FOUND,
        )
    return generations


@router.get(
    "/{project_id}/applications/{application_id}/generations/{generation_id}",
    response_model=ApplicationGenerationDetailResponse,
)
async def get_application_generation(
    project_id: uuid.UUID,
    application_id: uuid.UUID,
    generation_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member),
):
    """GET /api/v1/projects/{project_id}/applications/{application_id}/generations/{generation_id}

    Returns a persisted generation with its safe child metadata (modules and
    logical artifact metadata). Both ``application belongs to project`` and
    ``generation belongs to application`` are enforced at the query level.
    Artifact contents are never exposed (deferred to Sprint 6.5).
    """
    detail = await application_generation_read_service.get_generation(
        db,
        project_id,
        application_id,
        generation_id,
    )
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=GENERATION_NOT_FOUND,
        )
    return detail


# =====================================================================
# Sprint 6.5 — read-only artifact inspection
#
# A single generated artifact's bounded text payload. Strictly read-only:
# never writes, never mutates the workspace, never executes code, and never
# exposes physical server placement. Any failed read is surfaced with a
# scrub-safe status (404 / 413 / 415) and a path-free detail.
# =====================================================================

ARTIFACT_PAYLOAD_NOT_FOUND = "Artifact content not found."
ARTIFACT_TOO_LARGE = "The artifact payload exceeds the inspection size limit."
ARTIFACT_NOT_TEXT = "The artifact payload is not readable as text."
ARTIFACT_PATH_UNSAFE = "The artifact path cannot be inspected."


@router.get(
    "/{project_id}/applications/{application_id}/generations/{generation_id}/artifacts/{artifact_id}/content",
    response_model=ApplicationArtifactContentResponse,
)
async def get_application_artifact_content(
    project_id: uuid.UUID,
    application_id: uuid.UUID,
    generation_id: uuid.UUID,
    artifact_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
    membership: ProjectMembership = Depends(require_project_member),
):
    """GET /api/v1/projects/{project_id}/applications/{application_id}/generations/{generation_id}/artifacts/{artifact_id}/content

    Reads the browser-safe UTF-8 text payload of a single generated artifact
    for the generation. The payload is bounded by the server inspection limit
    and is never cached or persisted on the read path.
    """
    try:
        return await application_artifact_content_service.get_artifact_content(
            db,
            project_id=project_id,
            application_id=application_id,
            generation_id=generation_id,
            artifact_id=artifact_id,
        )
    except HTTPException:
        raise
    except ArtifactContentNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=ARTIFACT_PAYLOAD_NOT_FOUND,
        ) from None
    except ArtifactContentTooLargeError:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=ARTIFACT_TOO_LARGE,
        ) from None
    except ArtifactContentUnsupportedError:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=ARTIFACT_NOT_TEXT,
        ) from None
    except ArtifactContentPathError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=ARTIFACT_PATH_UNSAFE,
        ) from None
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The artifact payload could not be read.",
        ) from None