"""
Sprint 6.1 — Application Generation API schemas.

Public request/response DTOs for the application-generation endpoint.

These schemas define the HTTP-facing contract only. They do NOT:
  - execute code or shell commands
  - access the filesystem
  - make network calls
  - persist to a database
  - import or depend on internal orchestration/scaffolding services

Key design decisions:
  - The server-side workspace only ever carried by the internal pipeline
    remains out of all public DTOs. Client-supplied extra fields,
    including server filesystem placement, are rejected outright.
  - ``project_id`` is carried by the URL path, not the request body.
  - ``created_by`` is derived from the authenticated session, not the client.
  - The existing ``GenerationSpecification`` contract is safe for public
    exposure (no secrets, no internal metadata, no filesystem paths) and is
    summarized rather than duplicated.
  - Enums are represented as plain ``str`` fields, consistent with the
    project's existing schema conventions.
"""
import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


# =====================================================================
# 1. Public Request Schema
# =====================================================================

class ApplicationGenerationRequest(BaseModel):
    """Public request schema for initiating application generation.

    ``project_id`` is carried by the URL path and is NOT duplicated here.
    The server determines filesystem placement through controlled
    application-generation infrastructure; clients never supply it.
    ``created_by`` is derived from the authenticated session.

    Unknown or extra fields are rejected so no internal execution detail
    (for example a server filesystem location) can be smuggled through
    the request boundary.
    """

    source_plan_id: uuid.UUID = Field(
        ...,
        description="Approved source ProjectPlan identifier.",
    )
    template_id: uuid.UUID = Field(
        ...,
        description="Selected ApplicationTemplate identifier.",
    )
    technology_profile_id: uuid.UUID = Field(
        ...,
        description="Selected TechnologyProfile identifier.",
    )
    user_request: str = Field(
        default="",
        max_length=2000,
        description="Optional explicit user generation request.",
    )

    @field_validator("user_request")
    @classmethod
    def _strip_user_request(cls, v: str) -> str:
        return (v or "").strip()

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "source_plan_id": "550e8400-e29b-41d4-a716-446655440000",
                    "template_id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
                    "technology_profile_id": "6ba7b811-9dad-11d1-80b4-00c04fd430c8",
                    "user_request": "Generate MVP with authentication and incident reporting.",
                }
            ]
        },
    )


# =====================================================================
# 2. Application Response Schemas
# =====================================================================

class ApplicationSummaryResponse(BaseModel):
    """Safe, lightweight application identity for API responses.

    Derived from the persisted application record with only public-safe
    fields. Does not expose filesystem paths, internal relationship
    details, or provider-specific information.
    """

    id: uuid.UUID
    project_id: uuid.UUID
    source_plan_id: Optional[uuid.UUID] = None
    template_id: Optional[uuid.UUID] = None
    technology_profile_id: Optional[uuid.UUID] = None
    name: str
    description: Optional[str] = None
    status: str
    created_by: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# =====================================================================
# 3. Generation Audit Response Schemas
# =====================================================================

class ApplicationGenerationResponse(BaseModel):
    """Public response schema for a persisted generation attempt.

    Contains audit-level information about a single generation run.
    Does not expose raw provider errors, stack traces, secrets,
    or filesystem paths. Error fields carry only scrub-safe summaries.
    """

    id: uuid.UUID
    project_id: uuid.UUID
    source_plan_id: uuid.UUID
    source_plan_version: int
    template_id: uuid.UUID
    technology_profile_id: uuid.UUID
    status: str
    agent_type: str
    agent_version: str
    prompt_version: str
    provider: str
    model: str
    user_request: str = ""
    latency_ms: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    created_by: Optional[uuid.UUID] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# =====================================================================
# 4. Module Response Schema
# =====================================================================

class ApplicationModuleResponse(BaseModel):
    """Public response schema for a persisted application module.

    Derived from the persisted module record with only public-safe
    fields. Does not expose internal relationship implementation details.
    """

    id: uuid.UUID
    application_id: uuid.UUID
    module_code: str
    name: str
    description: Optional[str] = None
    module_type: Optional[str] = None
    source_task_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# =====================================================================
# 5. Artifact Response Schema
# =====================================================================

class ApplicationArtifactResponse(BaseModel):
    """Public response schema for a persisted application artifact.

    ``artifact_path`` represents the generated application's logical
    relative artifact path, not a server filesystem location.

    Does NOT expose:
      - server filesystem placement
      - absolute filesystem paths
      - internal workspace details
    """

    id: uuid.UUID
    application_id: uuid.UUID
    generation_id: Optional[uuid.UUID] = None
    module_id: Optional[uuid.UUID] = None
    source_task_id: Optional[uuid.UUID] = None
    artifact_path: str
    artifact_type: Optional[str] = None
    size: Optional[int] = None
    sha256: Optional[str] = None
    status: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# =====================================================================
# 6. Scaffolding Artifact Record Schema
# =====================================================================

class ScaffoldingArtifactResponse(BaseModel):
    """Public representation of a single scaffolding artifact record.

    Derived from the internal persisted-artifact record with only
    safe, deterministic fields. Does not expose filesystem information.
    """

    path: str
    size: int
    sha256: str
    artifact_type: Optional[str] = None
    module_code: Optional[str] = None
    source_task_code: Optional[str] = None


# =====================================================================
# 7. Scaffolding Result Schema
# =====================================================================

class ScaffoldingResultResponse(BaseModel):
    """Public representation of the scaffolding lifecycle outcome.

    Exposes generation/application identifiers and artifact records
    without leaking internal state or filesystem placement.
    """

    generation_status: str
    project_id: str
    generation_id: str
    application_id: str
    artifacts: List[ScaffoldingArtifactResponse] = []


# =====================================================================
# 8. Evaluation Response Schema
# =====================================================================

class ApplicationGenerationEvaluationResponse(BaseModel):
    """Public response schema for the scaffolding evaluation result.

    Exposes only deterministic, pure evaluation metrics. Does not
    introduce new metrics or modify evaluator semantics.
    """

    success: bool
    artifact_count: int
    module_count: int
    manifest_count: int
    external_dependency_count: int
    requirement_traceability_coverage: float
    architecture_traceability_coverage: float
    task_traceability_coverage: float
    reproducible: bool
    generation_latency_ms: Optional[int] = None
    scaffolding_latency_ms: Optional[int] = None


# =====================================================================
# 9. Generation Specification Summary Schema
# =====================================================================

class GenerationSpecificationSummaryResponse(BaseModel):
    """Public summary of a GenerationSpecification.

    The full specification contract is safe for public exposure (no
    secrets, no internal metadata, no filesystem paths). This summary
    provides the high-level structure without duplicating the entire
    specification payload.
    """

    schema_version: str
    application_name: Optional[str] = None
    application_code: Optional[str] = None
    module_count: int = 0
    artifact_count: int = 0
    external_dependency_count: int = 0
    has_traceability: bool = False


# =====================================================================
# 10. Composite Generation Response Schema
# =====================================================================

class ApplicationGenerateResponse(BaseModel):
    """Top-level response schema for a successful application generation.

    Composes the persisted application summary, generation audit, a
    specification summary, modules, artifacts, and the evaluation into a
    single response suitable for the generation API endpoint.
    """

    application: ApplicationSummaryResponse
    generation: ApplicationGenerationResponse
    specification_summary: Optional[GenerationSpecificationSummaryResponse] = None
    modules: List[ApplicationModuleResponse] = []
    artifacts: List[ApplicationArtifactResponse] = []
    evaluation: Optional[ApplicationGenerationEvaluationResponse] = None


# =====================================================================
# 13. Artifact Text Payload Response Schema (Sprint 6.5 inspection)
# =====================================================================

class ApplicationArtifactContentResponse(BaseModel):
    """Public response schema for reading one generated artifact's text.

    ``artifact_path`` is the persisted logical relative path; the physical
    server location is never exposed. ``size`` / ``sha256`` describe the exact
    bytes served. Only bounded, UTF-8 text payloads are ever returned.
    """

    id: uuid.UUID
    application_id: uuid.UUID
    generation_id: Optional[uuid.UUID] = None
    module_id: Optional[uuid.UUID] = None
    artifact_path: str
    artifact_type: Optional[str] = None
    size: int
    sha256: str
    content: str

    model_config = ConfigDict(from_attributes=True)


# =====================================================================
# 11. Generation Summary Response (for listings)
# =====================================================================

class ApplicationGenerationSummaryResponse(BaseModel):
    """Lightweight summary schema for generation listings.

    Derived from the persisted generation audit record with only
    public-safe fields. Suitable for list endpoints and summary views.
    """

    id: uuid.UUID
    project_id: uuid.UUID
    source_plan_id: uuid.UUID
    source_plan_version: int
    template_id: uuid.UUID
    technology_profile_id: uuid.UUID
    status: str
    agent_type: str
    agent_version: str
    prompt_version: str
    provider: str
    model: str
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    latency_ms: Optional[int] = None
    created_by: Optional[uuid.UUID] = None
    created_at: datetime
    error_code: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


# =====================================================================
# 12. Generation Detail Response Schema (read APIs)
# =====================================================================

class ApplicationGenerationDetailResponse(BaseModel):
    """Public response schema for a persisted generation read.

    Composes the persisted application summary, generation audit, and the
    read-only child metadata (modules / logical artifact metadata) exactly as
    the Sprint 6.1 generation pipeline response does, minus the scaffolding
    evaluation.

    Scaffolding evaluation is NOT persisted (Sprint 5.5F evaluation is
    transient during orchestration), so this read DTO intentionally carries no
    ``evaluation`` field: reads never recompute evaluation and never fabricate
    it. ``specification_summary`` (when present) is derived from the already
    persisted generation specification and never from filesystem contents.
    """

    application: ApplicationSummaryResponse
    generation: ApplicationGenerationResponse
    specification_summary: Optional[GenerationSpecificationSummaryResponse] = None
    modules: List[ApplicationModuleResponse] = []
    artifacts: List[ApplicationArtifactResponse] = []