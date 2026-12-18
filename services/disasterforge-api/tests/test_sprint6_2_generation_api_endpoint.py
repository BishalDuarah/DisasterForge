"""
Sprint 6.2 — POST /api/v1/projects/{project_id}/applications/generate

Tests the application-generation HTTP endpoint:

  A.  Registration + OpenAPI shape (single POST for generation; Sprint 6.3
      adds four read-only GETs — no other mutating endpoints).
  B.  Request contract: project_id from the URL path only; server-controlled
      host placement; created_by derived from session; extra fields rejected.
  C.  Authentication / authorization (401 / 403; all five project roles).
  D.  Request validation (malformed UUID, missing/invalid fields, oversized
      user_request, forbidden fields like workspace_root).
  E.  Delegation: the route is thin — a single coordinator call carries the
      correct internal request, a deterministic ScaffoldingEngine, and a
      server-allocated per-generation workspace (never client-supplied).
  F.  Real end-to-end pipeline (context -> spec -> validation -> scaffolding ->
      persistence -> evaluation) via the coordinator with DB-backed sources.
  G.  Safe error mapping: domain errors -> 4xx, infrastructure -> 5xx, with
      scrub-safe details that never leak exception internals.
  H.  Project / workspace isolation: fresh, server-controlled workspaces.
  I.  Alembic head remains ``7a3e5b91c2d4`` (no migration for Sprint 6.2).

Uses MockProvider and recording agents; no real LLM calls are made.
"""
from __future__ import annotations

import asyncio
import re
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from ai_engine.agents.generation import (
    GenerationAgentError,
    GenerationProviderError,
    GenerationOutputParseError,
    GenerationSpecificationValidationError,
    InvalidGenerationInput,
)
from ai_engine.providers.base import LLMProviderError, LLMTimeoutError
from app.api.dependencies import get_application_generation_coordinator
from app.api.routes.applications import _error_status_detail
from app.core.config import settings
from app.db.session import async_session_maker
from app.main import app
from app.models.application import (
    Application,
    ApplicationArtifact,
    ApplicationModule,
)
from app.models.application_generation import ApplicationGeneration
from app.models.organization import Organization
from app.models.project import Project, ProjectMembership
from app.repositories.application import ApplicationRepository
from app.repositories.application_generation import ApplicationGenerationRepository
from app.repositories.template import ApplicationTemplateRepository
from app.schemas.application_generation import (
    ApplicationArtifactResponse,
    ApplicationGenerateResponse,
    ApplicationGenerationEvaluationResponse,
    ApplicationGenerationResponse,
    ApplicationModuleResponse,
    ApplicationSummaryResponse,
    GenerationSpecificationSummaryResponse,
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
    application_generation_service,
)
from app.services.application_generation_coordinator import (
    ApplicationGenerationCoordinator,
    ApplicationGenerationCoordinatorError,
    GenerationResponseAssemblyError,
    GenerationWorkspaceAllocator,
)
from app.services.generation_context import (
    GenerationArchitectureUnavailableError,
    GenerationContextAssemblyError,
    GenerationContextError,
    GenerationProjectNotFoundError,
    GenerationRequirementsUnavailableError,
    GenerationSourcePlanNotApprovedError,
    GenerationSourcePlanNotFoundError,
    GenerationTechnologyProfileUnavailableError,
    GenerationTemplateUnavailableError,
)
from app.services.generation_orchestrator import (
    ApplicationGenerationOrchestrator,
    GenerationRequest,
    GenerationValidationGateError,
    OrchestrationResult,
    OrchestrationStage,
)
from app.services.scaffolding.errors import (
    ExistingArtifactError,
    ScaffoldingError,
)
from app.services.scaffolding_lifecycle import (
    GenerationNotReadyError,
    GenerationSpecificationUnacceptableError,
    PersistedArtifactRecord,
    ScaffoldingLifecycleError,
    ScaffoldingLifecycleResult,
    ScaffoldingLifecycleService,
    scaffolding_lifecycle_service,
)
from app.services.scaffolding.engine import ScaffoldingEngine, StaticTextRenderer
from app.services.scaffolding_evaluation import (
    ScaffoldingEvaluationResult,
    scaffolding_evaluator,
)
from app.services.template import (
    DefinitionUnavailableError,
    InvalidConfigurationError,
    InvalidStatusError,
    TechnologyProfileNotFoundError,
    TemplateNotFoundError,
)
from app.services.auth import decode_access_token

# Reuse the proven Sprint 5.6 seed/spec helpers directly.
from tests.test_sprint5_6b_generation_context import _seed_full_project
from tests.test_sprint5_6f_full_orchestration import (
    ModelBackedMockProvider,
    _RecordingAgent,
    _db_aligned_specification,
)

# Enforce mock LLM provider for all tests.
settings.LLM_PROVIDER = "mock"

ENDPOINT = "/api/v1/projects/{project_id}/applications/generate"

# Sprint 6.3 read endpoints (asserted against the Router for surface control).
READ_APPLICATION_LIST = "/api/v1/projects/{project_id}/applications"
READ_APPLICATION_DETAIL = (
    "/api/v1/projects/{project_id}/applications/{application_id}"
)
READ_GENERATION_LIST = (
    "/api/v1/projects/{project_id}/applications/{application_id}/generations"
)
READ_GENERATION_DETAIL = (
    "/api/v1/projects/{project_id}/applications/{application_id}/generations/{generation_id}"
)
# Sprint 6.5 read-only artifact inspection endpoint.
READ_ARTIFACT_CONTENT = (
    "/api/v1/projects/{project_id}/applications/{application_id}"
    "/generations/{generation_id}/artifacts/{artifact_id}/content"
)


# ---------------------------------------------------------------------------
# API auth helpers (Sprint 4 conventions)
# ---------------------------------------------------------------------------

def create_user(client: TestClient, name: str, email: str, password: str = "password123"):
    response = client.post(
        "/api/v1/auth/register",
        json={"name": name, "email": email, "password": password},
    )
    assert response.status_code == status.HTTP_201_CREATED
    return response.json()


def login_user(client: TestClient, email: str, password: str = "password123"):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == status.HTTP_200_OK
    return response.json()


def get_headers(token_resp):
    return {"Authorization": f"Bearer {token_resp['access_token']}"}


def _run(coro) -> Any:
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# ORM seeding helpers
# ---------------------------------------------------------------------------

def _new_email() -> str:
    return f"spr62-{uuid.uuid4().hex[:10]}@test.com"


def _seed_project(client: TestClient, role: str = "OWNER") -> Dict[str, Any]:
    """Register an API user and seed an org + project + membership row."""
    email = _new_email()
    create_user(client, "ApiUser", email)
    token_resp = login_user(client, email)
    headers = get_headers(token_resp)
    user_id = uuid.UUID(decode_access_token(token_resp["access_token"])["sub"])

    async def _seed() -> uuid.UUID:
        org_id = uuid.uuid4()
        project_id = uuid.uuid4()
        async with async_session_maker() as session:
            session.add(Organization(id=org_id, name=f"Org-{org_id.hex[:6]}"))
            session.add(
                Project(
                    id=project_id,
                    name=f"Project-{project_id.hex[:6]}",
                    description="API test project",
                    disaster_type="flood",
                    organization_id=org_id,
                )
            )
            session.add(
                ProjectMembership(
                    project_id=project_id,
                    user_id=user_id,
                    role=role,
                )
            )
            await session.commit()
        return project_id

    project_id = _run(_seed())
    return {"headers": headers, "user_id": user_id, "project_id": project_id}


async def _build_full_project(session, *, user_id: uuid.UUID, role: str = "OWNER", suffix: str = ""):
    """Seed the full approved project (Sprint 5.6B) + profile association +
    project membership for the authenticated (API) user."""
    seed = await _seed_full_project(session, suffix=suffix)
    tpl_repo = ApplicationTemplateRepository()
    await tpl_repo.associate_profile(session, seed.template, seed.profile)
    session.add(
        ProjectMembership(
            project_id=seed.project.id,
            user_id=user_id,
            role=role,
        )
    )
    await session.commit()
    return seed


# ---------------------------------------------------------------------------
# Request / response fixtures
# ---------------------------------------------------------------------------

def _body(**overrides: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "source_plan_id": str(uuid.uuid4()),
        "template_id": str(uuid.uuid4()),
        "technology_profile_id": str(uuid.uuid4()),
        "user_request": "Build the flood-response dispatch application.",
    }
    payload.update(overrides)
    return payload


def _url(project_id: uuid.UUID) -> str:
    return ENDPOINT.format(project_id=project_id)


def _canned_generation_response(project_id: uuid.UUID) -> ApplicationGenerateResponse:
    """Fully-valid public response for the stub-coordinator tests."""
    now = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    plan_id = uuid.uuid4()
    template_id = uuid.uuid4()
    profile_id = uuid.uuid4()
    application_id = uuid.uuid4()
    generation_id = uuid.uuid4()
    return ApplicationGenerateResponse(
        application=ApplicationSummaryResponse(
            id=application_id,
            project_id=project_id,
            source_plan_id=plan_id,
            template_id=template_id,
            technology_profile_id=profile_id,
            name="Sample Application",
            description="Generated sample application.",
            status="GENERATED",
            created_by=None,
            created_at=now,
            updated_at=now,
        ),
        generation=ApplicationGenerationResponse(
            id=generation_id,
            project_id=project_id,
            source_plan_id=plan_id,
            source_plan_version=1,
            template_id=template_id,
            technology_profile_id=profile_id,
            status="GENERATED",
            agent_type="GenerationSpecificationAgent",
            agent_version="generation-specification-v1",
            prompt_version="1.0",
            provider="mock",
            model="deterministic-test-model",
            user_request="",
            created_by=None,
            created_at=now,
        ),
        specification_summary=GenerationSpecificationSummaryResponse(
            schema_version="1.0",
            application_name="Sample Application",
            application_code="sample-generic-app",
            module_count=2,
            artifact_count=6,
            external_dependency_count=3,
            has_traceability=True,
        ),
        modules=[
            ApplicationModuleResponse(
                id=uuid.uuid4(),
                application_id=application_id,
                module_code="core",
                name="Core",
                created_at=now,
                updated_at=now,
            )
        ],
        artifacts=[
            ApplicationArtifactResponse(
                id=uuid.uuid4(),
                application_id=application_id,
                generation_id=generation_id,
                artifact_path="core/main.py",
                artifact_type="SOURCE",
                status="GENERATED",
                created_at=now,
                updated_at=now,
            )
        ],
        evaluation=ApplicationGenerationEvaluationResponse(
            success=True,
            artifact_count=6,
            module_count=2,
            manifest_count=0,
            external_dependency_count=3,
            requirement_traceability_coverage=1.0,
            architecture_traceability_coverage=1.0,
            task_traceability_coverage=1.0,
            reproducible=True,
            generation_latency_ms=None,
            scaffolding_latency_ms=None,
        ),
    )


class _StubCoordinator:
    """Injected coordinator returning a canned response or raising an error."""

    def __init__(
        self,
        response: Optional[ApplicationGenerateResponse] = None,
        error: Optional[Exception] = None,
    ) -> None:
        self.response = response
        self.error = error
        self.calls = 0
        self.received: List[Dict[str, Any]] = []

    async def generate(self, db, *, project_id, request, created_by=None):
        self.calls += 1
        self.received.append(
            {"project_id": project_id, "request": request, "created_by": created_by}
        )
        if self.error is not None:
            raise self.error
        return self.response or _canned_generation_response(project_id)


class _SpyOrchestrator:
    """Records orchestrator delegations and returns a canned pipeline result."""

    def __init__(self, result: OrchestrationResult) -> None:
        self.result = result
        self.calls: List[Dict[str, Any]] = []

    async def orchestrate(self, db, *, request, engine):
        self.calls.append({"request": request, "engine": engine})
        return self.result


class _ProjectKeyedSpyOrchestrator:
    """Returns a per-project canned pipeline result during orchestration."""

    def __init__(self, results: Dict[uuid.UUID, OrchestrationResult]) -> None:
        self.results = dict(results)
        self.calls: List[Dict[str, Any]] = []

    async def orchestrate(self, db, *, request, engine):
        self.calls.append({"request": request, "engine": engine})
        result = self.results.get(request.project_id)
        if result is None:
            raise AssertionError("no canned result for project")
        return result


# ---------------------------------------------------------------------------
# Error mapping fixture table (unit-level, against the route mapper)
# ---------------------------------------------------------------------------

def _instantiate(error_cls: type) -> Exception:
    """Construct an instance of a (possibly parameterless) error class."""
    if error_cls in (ValueError,):
        return ValueError("boom")
    if error_cls in (Exception, RuntimeError):
        return error_cls("boom")
    for args in ((), ("boom",), (["boom"],), ({"n": 1},)):
        try:
            return error_cls(*args)
        except (TypeError, ValueError):
            continue
    raise AssertionError(f"cannot construct {error_cls.__name__}")


_MAPPING_TABLE: List[Dict[str, Any]] = [
    # --- 404 not found --------------------------------------------------
    {"class": GenerationProjectNotFoundError, "code": 404, "detail": "Project not found."},
    {"class": GenerationSourcePlanNotFoundError, "code": 404, "detail": "Source plan not found."},
    {"class": AppGenerationSourcePlanNotFoundError, "code": 404, "detail": "Source plan not found."},
    {"class": ApplicationSourcePlanNotFoundError, "code": 404, "detail": "Source plan not found."},
    {"class": TemplateNotFoundError, "code": 404, "detail": "Application template not found."},
    {"class": ApplicationTemplateNotFoundError, "code": 404, "detail": "Application template not found."},
    {"class": TechnologyProfileNotFoundError, "code": 404, "detail": "Technology profile not found."},
    {"class": ApplicationTechnologyProfileNotFoundError, "code": 404, "detail": "Technology profile not found."},
    {"class": ApplicationNotFoundError, "code": 404, "detail": "Application not found."},
    {"class": GenerationNotFoundError, "code": 404, "detail": "Generation record not found."},
    {"class": ProjectNotFoundError, "code": 404, "detail": "Project not found."},
    # --- 409 conflicts ----------------------------------------------------
    {"class": GenerationSourcePlanNotApprovedError, "code": 409, "detail": "Source plan is not approved."},
    {"class": AppGenerationSourcePlanNotApprovedError, "code": 409, "detail": "Source plan is not approved."},
    {"class": ApplicationSourcePlanNotApprovedError, "code": 409, "detail": "Source plan is not approved."},
    {"class": GenerationArchitectureUnavailableError, "code": 409, "detail": "The source architecture is not available in this project."},
    {"class": GenerationRequirementsUnavailableError, "code": 409, "detail": "No approved requirements are available in this project."},
    {"class": GenerationTemplateUnavailableError, "code": 409, "detail": "The application template is not available."},
    {"class": ApplicationTemplateUnavailableError, "code": 409, "detail": "The application template is not available."},
    {"class": GenerationTechnologyProfileUnavailableError, "code": 409, "detail": "The technology profile is not available."},
    {"class": TechnologyProfileUnavailableError, "code": 409, "detail": "The technology profile is not available."},
    {"class": DefinitionUnavailableError, "code": 409, "detail": "The requested definition is not available."},
    {"class": InvalidStatusError, "code": 409, "detail": "The record status does not allow this operation."},
    {"class": GenerationStatusTransitionError, "code": 409, "detail": "Generation status transition is not allowed."},
    {"class": GenerationNotEligibleError, "code": 409, "detail": "Generation is not eligible for this operation."},
    {"class": ExistingArtifactError, "code": 409, "detail": "A generated artifact destination already exists."},
    # --- 400 domain preconditions ----------------------------------------
    {"class": GenerationContextError, "code": 400, "detail": "Generation context could not be assembled."},
    {"class": GenerationContextAssemblyError, "code": 400, "detail": "Generation context could not be assembled."},
    {"class": GenerationValidationGateError, "code": 400, "detail": "Generation specification did not pass validation."},
    {"class": GenerationSpecificationUnacceptableError, "code": 400, "detail": "Generation specification failed semantic validation."},
    {"class": GenerationNotReadyError, "code": 400, "detail": "Generation is not ready for scaffolding."},
    {"class": GenerationSpecificationInvalidError, "code": 400, "detail": "Generation specification is invalid."},
    {"class": GenerationSnapshotUnsafeError, "code": 400, "detail": "Generation input snapshot is unsafe."},
    {"class": GenerationUnsafeErrorMessageError, "code": 400, "detail": "Generation failure message is unsafe."},
    {"class": ScaffoldingLifecycleError, "code": 400, "detail": "Scaffolding lifecycle failed."},
    {"class": ScaffoldingError, "code": 400, "detail": "Scaffolding failed."},
    {"class": InvalidConfigurationError, "code": 400, "detail": "The configuration is invalid."},
    {"class": InvalidGenerationInput, "code": 400, "detail": "Generation input is invalid."},
    # --- 502 infrastructure -----------------------------------------------
    {"class": ApplicationGenerationCoordinatorError, "code": 502, "detail": "Application generation failed."},
    {"class": GenerationResponseAssemblyError, "code": 502, "detail": "Application generation failed."},
    {"class": LLMProviderError, "code": 502, "detail": "Application generation failed."},
    {"class": LLMTimeoutError, "code": 502, "detail": "Application generation failed."},
    {"class": GenerationAgentError, "code": 502, "detail": "Application generation failed."},
    {"class": GenerationProviderError, "code": 502, "detail": "Application generation failed."},
    {"class": GenerationOutputParseError, "code": 502, "detail": "Application generation failed."},
    {"class": GenerationSpecificationValidationError, "code": 502, "detail": "Application generation failed."},
    # --- safe fallbacks -----------------------------------------------------
    {"class": ValueError, "code": 400, "detail": "Application generation failed."},
    {"class": RuntimeError, "code": 502, "detail": "Application generation failed."},
]


# ---------------------------------------------------------------------------
# Dependency override helpers
# ---------------------------------------------------------------------------

@contextmanager
def _override_coordinator(coordinator: Any):
    app.dependency_overrides[get_application_generation_coordinator] = (
        lambda: coordinator
    )
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_application_generation_coordinator, None)


# =====================================================================
# A. Registration + OpenAPI shape
# =====================================================================


class TestOpenApiShape:
    def test_generate_endpoint_registered(self):
        paths = app.openapi()["paths"]
        assert ENDPOINT in paths
        operations = set(paths[ENDPOINT].keys())
        assert operations == {"post"}

    def test_openapi_response_model_is_composite(self):
        post_op = app.openapi()["paths"][ENDPOINT]["post"]
        resp = post_op["responses"]["200"]["content"]["application/json"]["schema"]
        assert "$ref" in resp
        ref = resp["$ref"].split("/")[-1]
        schema = app.openapi()["components"]["schemas"][ref]
        for field in (
            "application",
            "generation",
            "specification_summary",
            "modules",
            "artifacts",
            "evaluation",
        ):
            assert field in schema["properties"], field

    def test_openapi_request_schema_is_lean(self):
        post_op = app.openapi()["paths"][ENDPOINT]["post"]
        body_ref = post_op["requestBody"]["content"]["application/json"]["schema"]
        schema = app.openapi()["components"]["schemas"][body_ref["$ref"].split("/")[-1]]
        props = set(schema["properties"].keys())
        assert props == {
            "source_plan_id",
            "template_id",
            "technology_profile_id",
            "user_request",
        }
        # The client can never smuggle server-controlled fields.
        assert "project_id" not in props
        assert "created_by" not in props
        assert "workspace_root" not in props
        assert schema.get("additionalProperties") is False

    def test_no_unapproved_mutating_endpoints_beyond_generate(self):
        """Sprint 6.3 adds read-only GETs; only the generate POST mutates."""
        openapi_paths = app.openapi()["paths"]
        paths = set(openapi_paths)
        application_paths = {p for p in paths if "/applications" in p}
        expected = {
            ENDPOINT,
            READ_APPLICATION_LIST,
            READ_APPLICATION_DETAIL,
            READ_GENERATION_LIST,
            READ_GENERATION_DETAIL,
            READ_ARTIFACT_CONTENT,
        }
        assert application_paths == expected
        # POST is restricted to the generate path; every other endpoint is read.
        for path in application_paths - {ENDPOINT}:
            assert list(openapi_paths[path].keys()) == ["get"]


# =====================================================================
# C. Authentication / authorization
# =====================================================================


class TestAccessControl:
    def test_unauthenticated_request_is_401(self, client: TestClient):
        response = client.post(
            _url(uuid.uuid4()),
            json=_body(),
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_non_member_is_403(self, client: TestClient):
        owner = _seed_project(client, role="OWNER")
        outsider_email = _new_email()
        create_user(client, "Outsider", outsider_email)
        outsider_headers = get_headers(login_user(client, outsider_email))

        response = client.post(
            _url(owner["project_id"]),
            json=_body(),
            headers=outsider_headers,
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @pytest.mark.parametrize("role", ["OWNER", "MANAGER", "DEVELOPER", "RESEARCHER", "REVIEWER"])
    def test_all_project_roles_authorized(self, client: TestClient, role: str):
        ctx = _seed_project(client, role=role)
        stub = _StubCoordinator()
        with _override_coordinator(stub):
            response = client.post(
                _url(ctx["project_id"]),
                json=_body(),
                headers=ctx["headers"],
            )
        assert response.status_code == status.HTTP_200_OK
        assert stub.calls == 1
        assert stub.received[0]["project_id"] == ctx["project_id"]
        assert stub.received[0]["created_by"] == ctx["user_id"]

    def test_created_by_is_derived_from_session(self, client: TestClient):
        ctx = _seed_project(client)
        stub = _StubCoordinator()
        with _override_coordinator(stub):
            response = client.post(
                _url(ctx["project_id"]),
                json=_body(),
                headers=ctx["headers"],
            )
        assert response.status_code == status.HTTP_200_OK
        assert stub.received[0]["created_by"] == ctx["user_id"]


# =====================================================================
# D. Request validation (422)
# =====================================================================


class TestRequestValidation:
    def _member_client(self, client: TestClient) -> Dict[str, Any]:
        return _seed_project(client, role="OWNER")

    def test_invalid_project_uuid_is_422(self, client: TestClient):
        ctx = self._member_client(client)
        response = client.post(
            ENDPOINT.format(project_id="not-a-uuid"),
            json=_body(),
            headers=ctx["headers"],
        )
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_missing_source_plan_id_is_422(self, client: TestClient):
        ctx = self._member_client(client)
        body = _body()
        body.pop("source_plan_id")
        response = client.post(_url(ctx["project_id"]), json=body, headers=ctx["headers"])
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_invalid_field_uuid_is_422(self, client: TestClient):
        ctx = self._member_client(client)
        response = client.post(
            _url(ctx["project_id"]),
            json=_body(source_plan_id="not-a-uuid"),
            headers=ctx["headers"],
        )
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_oversized_user_request_is_422(self, client: TestClient):
        ctx = self._member_client(client)
        response = client.post(
            _url(ctx["project_id"]),
            json=_body(user_request="x" * 2001),
            headers=ctx["headers"],
        )
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_extra_workspace_root_field_rejected_422(self, client: TestClient):
        ctx = self._member_client(client)
        body = _body()
        body["workspace_root"] = "C:/tmp/attacker-controlled"
        response = client.post(_url(ctx["project_id"]), json=body, headers=ctx["headers"])
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        assert "workspace_root" in response.text

    def test_extra_created_by_field_rejected_422(self, client: TestClient):
        ctx = self._member_client(client)
        body = _body()
        body["created_by"] = str(uuid.uuid4())
        response = client.post(_url(ctx["project_id"]), json=body, headers=ctx["headers"])
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    def test_extra_project_id_field_rejected_422(self, client: TestClient):
        ctx = self._member_client(client)
        body = _body()
        body["project_id"] = str(uuid.uuid4())
        response = client.post(_url(ctx["project_id"]), json=body, headers=ctx["headers"])
        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


# =====================================================================
# G. Safe error mapping (unit-level, full table)
# =====================================================================


class TestErrorMappingTable:
    @pytest.mark.parametrize("entry", _MAPPING_TABLE, ids=lambda e: e["class"].__name__)
    def test_maps_each_domain_error(self, entry):
        exc = _instantiate(entry["class"])
        code, detail = _error_status_detail(exc)
        assert code == entry["code"]
        assert detail == entry["detail"]

    def test_does_not_reorder_409_over_400_for_scaffolding_conflicts(self):
        # ExistingArtifactError is also a ScaffoldingError: it must map to 409,
        # not to the ScaffoldingError 400.
        code, detail = _error_status_detail(_instantiate(ExistingArtifactError))
        assert (code, detail) == (
            409,
            "A generated artifact destination already exists.",
        )

    def test_generic_value_error_is_400_not_500(self):
        code, detail = _error_status_detail(ValueError("secret internal detail"))
        assert code == status.HTTP_400_BAD_REQUEST
        assert "secret" not in detail

    def test_generic_exception_is_502_without_leak(self):
        code, detail = _error_status_detail(RuntimeError("secret internal detail"))
        assert code == status.HTTP_502_BAD_GATEWAY
        assert "secret" not in detail


# =====================================================================
# G (API level). Safe error mapping through the HTTP adapter
# =====================================================================


class TestApiErrorMapping:
    @pytest.mark.parametrize(
        ("exc", "expected_code", "expected_detail"),
        [
            (
                GenerationProjectNotFoundError("boom"),
                404,
                "Project not found.",
            ),
            (
                GenerationSourcePlanNotApprovedError("boom"),
                409,
                "Source plan is not approved.",
            ),
            (
                GenerationValidationGateError(),
                400,
                "Generation specification did not pass validation.",
            ),
            (
                GenerationNotReadyError(),
                400,
                "Generation is not ready for scaffolding.",
            ),
            (
                ApplicationGenerationCoordinatorError("boom"),
                502,
                "Application generation failed.",
            ),
        ],
        ids=lambda arg: arg.__class__.__name__ if isinstance(arg, Exception) else str(arg),
    )
    def test_domain_errors_map_to_safe_http_status(
        self, client: TestClient, exc, expected_code, expected_detail
    ):
        ctx = _seed_project(client)
        stub = _StubCoordinator(error=exc)
        with _override_coordinator(stub):
            response = client.post(
                _url(ctx["project_id"]),
                json=_body(),
                headers=ctx["headers"],
            )
        assert response.status_code == expected_code
        assert response.json()["detail"] == expected_detail

    def test_exception_message_never_leaks(self, client: TestClient):
        ctx = _seed_project(client)
        stub = _StubCoordinator(error=ValueError("super-secret-db-credential"))
        with _override_coordinator(stub):
            response = client.post(
                _url(ctx["project_id"]),
                json=_body(),
                headers=ctx["headers"],
            )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "super-secret-db-credential" not in response.text

    def test_unexpected_exception_returns_502_without_leak(self, client: TestClient):
        ctx = _seed_project(client)
        stub = _StubCoordinator(error=RuntimeError("api-key-abcdef123456"))
        with _override_coordinator(stub):
            response = client.post(
                _url(ctx["project_id"]),
                json=_body(),
                headers=ctx["headers"],
            )
        assert response.status_code == status.HTTP_502_BAD_GATEWAY
        assert "api-key-abcdef123456" not in response.text
        assert response.json()["detail"] == "Application generation failed."

    def test_error_response_shape_has_only_detail(self, client: TestClient):
        ctx = _seed_project(client)
        stub = _StubCoordinator(error=GenerationProjectNotFoundError("boom"))
        with _override_coordinator(stub):
            response = client.post(
                _url(ctx["project_id"]),
                json=_body(),
                headers=ctx["headers"],
            )
        assert set(response.json().keys()) == {"detail"}


# =====================================================================
# E. Thin route + coordinator delegation (spy orchestrator)
# =====================================================================


class TestCoordinatorDelegation:
    async def _seed_readback(self, session, *, seed, user_id: uuid.UUID):
        """Persist an Application/Generation/module/artifact for read-back."""
        app_repo = ApplicationRepository()
        gen_repo = ApplicationGenerationRepository()

        application = await app_repo.create(
            session,
            project_id=seed.project.id,
            source_plan_id=seed.plan.id,
            name="Sample Generic Application",
            description="Deterministic read-back application.",
            created_by=user_id,
        )
        generation = await gen_repo.create(
            session,
            project_id=seed.project.id,
            source_plan_id=seed.plan.id,
            source_plan_version=seed.plan.version,
            template_id=seed.template.id,
            technology_profile_id=seed.profile.id,
            agent_type="GenerationSpecificationAgent",
            agent_version="generation-specification-v1",
            prompt_version="1.0",
            provider="ModelBackedMockProvider",
            model="deterministic-test-model",
            user_request="",
            input_snapshot={"user_request": ""},
            created_by=user_id,
        )
        generation.status = "GENERATED"
        await session.flush()

        module = await app_repo.create_module(
            session,
            application_id=application.id,
            module_code="core",
            name="Core Business Logic",
            module_type="BACKEND",
        )
        await app_repo.create_artifact(
            session,
            application_id=application.id,
            artifact_path="core/main.py",
            module_id=module.id,
            generation_id=generation.id,
            artifact_type="SOURCE",
            status="GENERATED",
            size=12,
            sha256="0" * 64,
        )
        await session.commit()
        return {"application": application, "generation": generation}

    def _canned_pipeline_result(self, *, seed, application, generation):
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        scaffolding = ScaffoldingLifecycleResult(
            generation_status="GENERATED",
            project_id=str(seed.project.id),
            generation_id=str(generation.id),
            application_id=str(application.id),
            workspace=".",
            artifacts=(
                PersistedArtifactRecord(
                    path="core/main.py",
                    size=12,
                    sha256="0" * 64,
                    artifact_type="SOURCE",
                    module_code="core",
                ),
            ),
        )
        evaluation = ScaffoldingEvaluationResult(
            success=True,
            artifact_count=6,
            module_count=2,
            manifest_count=0,
            external_dependency_count=3,
            requirement_traceability_coverage=0.75,
            architecture_traceability_coverage=5 / 6,
            task_traceability_coverage=1.0,
            reproducible=True,
            generation_latency_ms=None,
            scaffolding_latency_ms=None,
        )
        return OrchestrationResult(
            status="SUCCESS",
            stage=OrchestrationStage.EVALUATION,
            generation_id=str(generation.id),
            specification=spec,
            scaffolding=scaffolding,
            evaluation=evaluation,
            errors=(),
        )

    @pytest.mark.anyio
    async def test_delegates_single_call_with_server_workspace(
        self, client: TestClient, tmp_path
    ):
        email = _new_email()
        create_user(client, "ApiUser", email)
        token_resp = login_user(client, email)
        user_id = uuid.UUID(decode_access_token(token_resp["access_token"])["sub"])
        headers = get_headers(token_resp)

        async with async_session_maker() as session:
            seed = await _build_full_project(
                session, user_id=user_id, role="OWNER"
            )
            records = await self._seed_readback(session, seed=seed, user_id=user_id)

        result = self._canned_pipeline_result(
            seed=seed,
            application=records["application"],
            generation=records["generation"],
        )
        spy = _SpyOrchestrator(result)
        coordinator = ApplicationGenerationCoordinator(orchestrator=spy)
        assert isinstance(coordinator.engine, ScaffoldingEngine)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "workspaces")
        try:
            with _override_coordinator(coordinator):
                response = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                        user_request="  Build the flood-response MVP.  ",
                    ),
                    headers=headers,
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert response.status_code == status.HTTP_200_OK

        # Single delegation to the orchestrator.
        assert len(spy.calls) == 1
        call = spy.calls[0]
        request: GenerationRequest = call["request"]
        engine = call["engine"]

        # The deterministic default engine is used at the route level.
        assert isinstance(engine, ScaffoldingEngine)
        assert isinstance(engine.renderer, StaticTextRenderer)

        # Internal request carries the public selections + session identity.
        assert request.project_id == seed.project.id
        assert request.source_plan_id == seed.plan.id
        assert request.template_id == seed.template.id
        assert request.technology_profile_id == seed.profile.id
        assert request.created_by == user_id
        assert request.user_request == "Build the flood-response MVP."

        # Server-controlled, deterministic per-generation workspace.
        workspace = Path(request.workspace_root)
        assert str(workspace).startswith(str(tmp_path / "workspaces"))
        assert workspace.parent.name == f"project-{seed.project.id}"
        assert re.fullmatch(r"generation-[0-9a-f-]{36}", workspace.name)

        # Composite public response assembled from the read-back records.
        payload = response.json()
        assert payload["application"]["id"] == str(records["application"].id)
        assert payload["application"]["project_id"] == str(seed.project.id)
        assert payload["generation"]["id"] == str(records["generation"].id)
        assert payload["generation"]["status"] == "GENERATED"
        assert payload["generation"]["provider"] == "ModelBackedMockProvider"
        assert len(payload["modules"]) == 1
        assert payload["modules"][0]["module_code"] == "core"
        assert len(payload["artifacts"]) == 1
        assert payload["artifacts"][0]["artifact_path"] == "core/main.py"
        assert payload["specification_summary"]["module_count"] == 2
        assert payload["specification_summary"]["artifact_count"] == 6
        assert payload["evaluation"]["success"] is True

        # The workspace is never exposed in the response.
        assert "workspace" not in response.text
        assert request.workspace_root not in response.text

    @pytest.mark.anyio
    async def test_each_generation_gets_a_fresh_workspace(
        self, client: TestClient, tmp_path
    ):
        email = _new_email()
        create_user(client, "ApiUser", email)
        token_resp = login_user(client, email)
        headers = get_headers(token_resp)
        user_id = uuid.UUID(decode_access_token(token_resp["access_token"])["sub"])

        async with async_session_maker() as session:
            seed = await _build_full_project(session, user_id=user_id)
            records = await self._seed_readback(session, seed=seed, user_id=user_id)

        result = self._canned_pipeline_result(
            seed=seed,
            application=records["application"],
            generation=records["generation"],
        )
        spy = _SpyOrchestrator(result)
        coordinator = ApplicationGenerationCoordinator(orchestrator=spy)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "workspaces")
        try:
            with _override_coordinator(coordinator):
                body = _body(
                    source_plan_id=str(seed.plan.id),
                    template_id=str(seed.template.id),
                    technology_profile_id=str(seed.profile.id),
                )
                first = client.post(_url(seed.project.id), json=body, headers=headers)
                second = client.post(_url(seed.project.id), json=body, headers=headers)
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert first.status_code == status.HTTP_200_OK
        assert second.status_code == status.HTTP_200_OK
        assert len(spy.calls) == 2
        ws1 = Path(spy.calls[0]["request"].workspace_root)
        ws2 = Path(spy.calls[1]["request"].workspace_root)
        assert ws1 != ws2
        assert ws1.parent == ws2.parent  # same project directory
        assert ws1.name != ws2.name  # fresh generation uuid each time

    @pytest.mark.anyio
    async def test_workspaces_are_isolated_per_project(
        self, client: TestClient, tmp_path
    ):
        email = _new_email()
        create_user(client, "ApiUser", email)
        token_resp = login_user(client, email)
        headers = get_headers(token_resp)
        user_id = uuid.UUID(decode_access_token(token_resp["access_token"])["sub"])

        seeds = []
        records_list = []
        async with async_session_maker() as session:
            for idx in range(2):
                seed = await _build_full_project(
                    session,
                    user_id=user_id,
                    role="OWNER",
                    suffix=f"iso{idx}",
                )
                records = await self._seed_readback(session, seed=seed, user_id=user_id)
                seeds.append(seed)
                records_list.append(records)

        spy = _ProjectKeyedSpyOrchestrator(
            {
                seed.project.id: self._canned_pipeline_result(
                    seed=seed,
                    application=records["application"],
                    generation=records["generation"],
                )
                for seed, records in zip(seeds, records_list)
            }
        )
        coordinator = ApplicationGenerationCoordinator(orchestrator=spy)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "workspaces")
        workspaces = []
        try:
            with _override_coordinator(coordinator):
                for seed in seeds:
                    response = client.post(
                        _url(seed.project.id),
                        json=_body(
                            source_plan_id=str(seed.plan.id),
                            template_id=str(seed.template.id),
                            technology_profile_id=str(seed.profile.id),
                        ),
                        headers=headers,
                    )
                    assert response.status_code == status.HTTP_200_OK
                    workspaces.append(
                        Path(spy.calls[-1]["request"].workspace_root)
                    )
        finally:
            settings.WORKSPACE_ROOT = original_root

        parent_dirs = {ws.parent.name for ws in workspaces}
        assert parent_dirs == {f"project-{seeds[0].project.id}", f"project-{seeds[1].project.id}"}
        assert workspaces[0] != workspaces[1]


# =====================================================================
# F. Real end-to-end pipeline through the coordinator (HTTP)
# =====================================================================


class TestRealPipeline:
    @pytest.mark.anyio
    async def test_full_pipeline_returns_composite_response(
        self, client: TestClient, tmp_path
    ):
        email = _new_email()
        create_user(client, "PipelineUser", email)
        token_resp = login_user(client, email)
        headers = get_headers(token_resp)
        user_id = uuid.UUID(decode_access_token(token_resp["access_token"])["sub"])

        async with async_session_maker() as session:
            seed = await _build_full_project(session, user_id=user_id)

        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        agent = _RecordingAgent(result=spec)
        orchestrator = ApplicationGenerationOrchestrator(
            specification_agent=agent,
            generation_service=application_generation_service,
            scaffolding_service=scaffolding_lifecycle_service,
            scaffolding_evaluator=scaffolding_evaluator,
        )
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "pipelines")
        try:
            with _override_coordinator(coordinator):
                response = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                        user_request="Generate the flood-response dispatch application.",
                    ),
                    headers=headers,
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert response.status_code == status.HTTP_200_OK
        payload = response.json()

        # Specification stage was reached exactly once.
        assert agent.execute_calls == 1

        # Application identity
        assert payload["application"]["project_id"] == str(seed.project.id)
        assert payload["application"]["status"] == "DRAFT"
        assert payload["application"]["source_plan_id"] == str(seed.plan.id)

        # Generation audit
        assert payload["generation"]["status"] == "GENERATED"
        assert payload["generation"]["project_id"] == str(seed.project.id)
        assert payload["generation"]["source_plan_id"] == str(seed.plan.id)
        assert payload["generation"]["template_id"] == str(seed.template.id)
        assert payload["generation"]["technology_profile_id"] == str(seed.profile.id)
        assert payload["generation"]["agent_type"] == "Generation Specification Agent"
        assert payload["generation"]["agent_version"] == "generation-specification-v1"
        assert payload["generation"]["prompt_version"] == "1.0"
        assert payload["generation"]["provider"] == "ModelBackedMockProvider"
        assert payload["generation"]["model"] == "deterministic-test-model"
        assert payload["generation"]["created_by"] == str(user_id)

        # Modules + artifacts persisted by the lifecycle
        assert payload["specification_summary"]["module_count"] == 2
        assert payload["specification_summary"]["artifact_count"] == 6
        assert payload["specification_summary"]["application_code"] == "sample-generic-app"
        assert {m["module_code"] for m in payload["modules"]} == {"core", "data"}
        assert len(payload["artifacts"]) == 6

        # Evaluation is deterministic and present
        assert payload["evaluation"]["success"] is True
        assert payload["evaluation"]["reproducible"] is True
        assert payload["evaluation"]["module_count"] == 2
        assert payload["evaluation"]["artifact_count"] == 6

        # Workspace is never exposed.
        assert "workspace" not in response.text

    @pytest.mark.anyio
    async def test_pipeline_persists_single_generation_application(
        self, client: TestClient, tmp_path
    ):
        email = _new_email()
        create_user(client, "PipelineUser", email)
        token_resp = login_user(client, email)
        headers = get_headers(token_resp)
        user_id = uuid.UUID(decode_access_token(token_resp["access_token"])["sub"])

        async with async_session_maker() as session:
            seed = await _build_full_project(session, user_id=user_id)

        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        orchestrator = ApplicationGenerationOrchestrator(
            specification_agent=_RecordingAgent(result=spec),
            generation_service=application_generation_service,
            scaffolding_service=scaffolding_lifecycle_service,
            scaffolding_evaluator=scaffolding_evaluator,
        )
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "pipelines")
        try:
            with _override_coordinator(coordinator):
                response = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=headers,
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert response.status_code == status.HTTP_200_OK

        async with async_session_maker() as session:
            applications = (
                await session.execute(
                    select(Application).where(Application.project_id == seed.project.id)
                )
            ).scalars().all()
            generations = (
                await session.execute(
                    select(ApplicationGeneration)
                    .where(ApplicationGeneration.project_id == seed.project.id)
                )
            ).scalars().all()
            module_count = (
                await session.execute(
                    select(func.count()).select_from(ApplicationModule)
                )
            ).scalar_one()
            artifact_count = (
                await session.execute(
                    select(func.count()).select_from(ApplicationArtifact)
                )
            ).scalar_one()

        assert len(applications) == 1
        assert applications[0].status == "DRAFT"
        assert len(generations) == 1
        assert generations[0].status == "GENERATED"
        assert generations[0].agent_version == "generation-specification-v1"
        assert module_count == 2
        assert artifact_count == 6


# =====================================================================
# H. Workspace allocator unit semantics
# =====================================================================


class TestWorkspaceAllocator:
    def test_path_shape_follows_server_root(self, tmp_path):
        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "gen-root")
        try:
            allocator = GenerationWorkspaceAllocator()
            project_id = uuid.uuid4()
            ws = allocator.allocate(project_id)
        finally:
            settings.WORKSPACE_ROOT = original_root
        assert str(ws).startswith(str(tmp_path / "gen-root"))
        assert ws.parent.name == f"project-{project_id}"
        assert re.fullmatch(r"generation-[0-9a-f-]{36}", ws.name)

    def test_allocator_ignores_client_input(self, tmp_path):
        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "gen-root")
        try:
            allocator = GenerationWorkspaceAllocator(root=None)
            project_id = uuid.uuid4()
            ws = allocator.allocate(project_id)
        finally:
            settings.WORKSPACE_ROOT = original_root
        # The workspace never derives from any client-supplied value: it is
        # always the server root + project + a fresh generation uuid.
        assert "attacker" not in str(ws)


# =====================================================================
# I. Alembic head integrity (no migration for Sprint 6.2)
# =====================================================================


class TestAlembicHeadIntegrity:
    def test_no_new_alembic_head(self):
        versions_dir = (
            Path(__file__).resolve().parent.parent / "alembic" / "versions"
        )
        revisions: Dict[str, Optional[str]] = {}
        for path in versions_dir.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            rev_m = re.search(
                r"revision[^\n]*=\s*['\"]([^'\"]+)['\"]", text
            )
            if not rev_m:
                continue
            rev = rev_m.group(1)
            down_m = re.search(
                r"down_revision[^\n]*=\s*(?:['\"]([^'\"]+)['\"]|None)",
                text,
            )
            down = down_m.group(1) if down_m and down_m.group(1) else None
            revisions[rev] = down

        down_revisions = {v for v in revisions.values() if v is not None}
        heads = {k for k in revisions if k not in down_revisions}
        assert heads == {"7a3e5b91c2d4"}