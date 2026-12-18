"""
Sprint 6.6 — Application Generation End-to-End Integration tests.

Validates the complete user-visible generation flow through the HTTP boundary
with DB-backed sources, deterministic workspace scaffolding, and artifact
inspection. No real LLM calls; all production orchestration services are
exercised.

Covers:
  A.  OpenAPI surface completeness — all six routes registered, correct
      methods, lean request schema, complete response schema, no workspace
      leakage in OpenAPI payload.
  B.  Full HTTP generation — POST triggers the real pipeline, returns a
      composite response with correct application/generation/modules/
      artifacts/evaluation fields; persists 1 Application, 1 Generation,
      2 Modules, 6 Artifacts in the DB.
  C.  Workspace creation and file structure — POST materializes a server-
      controlled workspace with all 6 artifacts at the expected relative
      paths; content SHA-256 matches the on-disk bytes.
  D.  Read API round-trip — GET application list/detail and GET generation
      list/detail return the persisted records with correct fields; no
      workspace_root, no physical_path, no content in the DTOs.
  E.  Artifact content API round-trip — GET artifact content returns the
      exact UTF-8 text, correct metadata (size, sha256 recomputed at read
      time matches what was written).
  F.  Request security — body containing workspace_root, created_by,
      project_id, or unknown fields is rejected with 422.
  G.  Project isolation — data seeded in project A is invisible to reads
      through project B's scope; cross-project artifact content reads
      return 404.
  H.  Failure recovery:
      H1. Provider failure -> 502, no Generation/Application rows
          persisted, no workspace directory left behind.
      H2. Validation gate failure -> 400, no Generation/Application rows,
          no workspace directory, error detail is scrubbed.
      H3. Collision (ExistingArtifactError) -> 409, FAILED Generation
          persisted with scrubbed error_message, subsequent attempt with
          fresh generation recovers to 200.
      H4. Subsequent success after failure — a full generation succeeds
          after a previous failed attempt on the same project.
  I.  DTO safety — every GET response contains no workspace_root, no
      physical_path, no filesystem root, no artifact content in
      list/detail summaries.
  J.  Workspace tampering — after real generation, replacing an artifact
      file with binary/oversized content on disk causes the content API
      to return safe 415/413 responses (defense-in-depth).
  K.  Alembic head remains ``7a3e5b91c2d4`` (no migration for Sprint 6.6).

Uses MockProvider and recording agents; no real LLM calls.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from ai_engine.agents.generation import GenerationProviderError
from app.api.dependencies import get_application_generation_coordinator
from app.core.config import settings
from app.db.session import async_session_maker
from app.main import app
from app.models.application import Application, ApplicationArtifact, ApplicationModule
from app.models.application_generation import ApplicationGeneration
from app.services.application_generation import application_generation_service
from app.services.application_generation_coordinator import ApplicationGenerationCoordinator
from app.services.artifact_content import application_artifact_content_service
from app.services.auth import decode_access_token
from app.services.generation_orchestrator import ApplicationGenerationOrchestrator
from app.services.generation_validator import ValidationResult
from app.services.scaffolding.engine import ScaffoldingEngine, StaticTextRenderer
from app.services.scaffolding.errors import ExistingArtifactError
from app.services.scaffolding_evaluation import scaffolding_evaluator
from app.services.scaffolding_lifecycle import scaffolding_lifecycle_service

from tests.test_sprint5_6b_generation_context import _seed_full_project
from tests.test_sprint5_6f_full_orchestration import (
    ModelBackedMockProvider,
    _RecordingAgent,
    _RecordingValidator,
    _RaisingAgent,
    _db_aligned_specification,
)
from tests.test_sprint6_2_generation_api_endpoint import (
    ENDPOINT,
    READ_APPLICATION_DETAIL,
    READ_APPLICATION_LIST,
    READ_ARTIFACT_CONTENT,
    READ_GENERATION_DETAIL,
    READ_GENERATION_LIST,
    _StubCoordinator,
    _build_full_project,
    _body,
    _new_email,
    _override_coordinator,
    create_user,
    get_headers,
    login_user,
)

settings.LLM_PROVIDER = "mock"


# ---------------------------------------------------------------------------
# Known artifact manifest from SPECIFICATION_OUTPUT (tests/fixtures/generation_fixtures.py)
# StaticTextRenderer writes artifact.code as inert UTF-8 text.
# ---------------------------------------------------------------------------

ARTIFACT_MANIFEST: Dict[str, str] = {
    "core/main.py": "app_entry",
    "core/services/validation.py": "validation_service",
    "core/config/settings.py": "config_settings",
    "data/models/requirement.py": "requirement_model",
    "data/models/validation.py": "validation_model",
    "tests/test_core.py": "app_tests",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _url(project_id: uuid.UUID) -> str:
    return ENDPOINT.format(project_id=project_id)


def _gen_url(
    project_id: uuid.UUID,
    application_id: uuid.UUID,
    generation_id: uuid.UUID,
) -> str:
    return (
        f"/api/v1/projects/{project_id}/applications/{application_id}"
        f"/generations/{generation_id}"
    )


def _artifact_content_url(
    project_id: uuid.UUID,
    application_id: uuid.UUID,
    generation_id: uuid.UUID,
    artifact_id: uuid.UUID,
) -> str:
    return (
        f"/api/v1/projects/{project_id}/applications/{application_id}"
        f"/generations/{generation_id}/artifacts/{artifact_id}/content"
    )


def _workspace_for(
    ws_root: str, project_id: str, generation_id: str
) -> Path:
    return Path(ws_root) / f"project-{project_id}" / f"generation-{generation_id}"


@pytest.fixture
def isolated_workspace(tmp_path: Path, monkeypatch):
    """Point ``settings.WORKSPACE_ROOT`` at a fresh temp dir for the whole
    test (POST + content GET both resolved through the same server root)."""
    monkeypatch.setattr(settings, "WORKSPACE_ROOT", str(tmp_path / "ws"))
    yield Path(settings.WORKSPACE_ROOT)


def _tamper_directory_link(workspace: Path, rel_dir: str, outside: Path) -> None:
    """Replace an existing artifact-containing directory with a link that
    escapes the workspace: a junction on Windows (``mklink /J`` needs no
    privileges), a plain symlink on POSIX. Raises pytest.skip if the platform
    cannot create the escaping link."""
    target_dir = workspace.joinpath(*rel_dir.split("/"))
    assert target_dir.is_dir()
    shutil.rmtree(target_dir)
    if sys.platform == "win32":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(target_dir), str(outside)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            pytest.skip(f"junction creation unavailable: {result.stderr}")
    else:
        try:
            target_dir.symlink_to(outside, target_is_directory=True)
        except OSError as exc:
            pytest.skip(f"symlink creation unavailable: {exc}")
    assert target_dir.is_junction() or target_dir.is_symlink()


class _CollidingEngine(ScaffoldingEngine):
    """Engine that always raises ExistingArtifactError on scaffold."""

    def scaffold(self, specification, workspace_root):  # type: ignore[override]
        raise ExistingArtifactError(
            "Artifact destination already exists; overwriting is not "
            "allowed."
        )


async def _seed_e2e(
    client: TestClient,
    *,
    suffix: str = "",
) -> dict:
    """Seed a full project + user + return context dict."""
    email = _new_email() if not suffix else f"spr66-{suffix}-{uuid.uuid4().hex[:6]}@test.com"
    create_user(client, "E2EUser", email)
    token_resp = login_user(client, email)
    headers = get_headers(token_resp)
    user_id = uuid.UUID(decode_access_token(token_resp["access_token"])["sub"])

    async with async_session_maker() as session:
        seed = await _build_full_project(session, user_id=user_id, suffix=suffix)
    return {
        "headers": headers,
        "user_id": user_id,
        "seed": seed,
        "project_id": str(seed.project.id),
    }


def _make_real_orchestrator(
    agent=None,
    validator=None,
) -> ApplicationGenerationOrchestrator:
    """Build orchestrator with real services and optional test doubles."""
    kwargs: Dict[str, Any] = dict(
        specification_agent=agent or _RecordingAgent(
            result=_db_aligned_specification(
                None, None, None  # placeholder; real seed used in tests
            )
        ),
        generation_service=application_generation_service,
        scaffolding_service=scaffolding_lifecycle_service,
        scaffolding_evaluator=scaffolding_evaluator,
    )
    if validator is not None:
        kwargs["specification_validator"] = validator
    return ApplicationGenerationOrchestrator(**kwargs)


def _orchestrator_for_seed(seed, *, agent=None, validator=None):
    """Build orchestrator wired to the seed's plan/template/profile."""
    spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
    return ApplicationGenerationOrchestrator(
        specification_agent=agent or _RecordingAgent(result=spec),
        generation_service=application_generation_service,
        scaffolding_service=scaffolding_lifecycle_service,
        scaffolding_evaluator=scaffolding_evaluator,
        **({"specification_validator": validator} if validator else {}),
    )


# =====================================================================
# A. OpenAPI surface completeness
# =====================================================================


class TestOpenApiSurface:
    def test_all_six_routes_registered(self):
        paths = app.openapi()["paths"]
        for path in (
            ENDPOINT,
            READ_APPLICATION_LIST,
            READ_APPLICATION_DETAIL,
            READ_GENERATION_LIST,
            READ_GENERATION_DETAIL,
            READ_ARTIFACT_CONTENT,
        ):
            assert path in paths, f"{path} not in OpenAPI"

    def test_generate_is_post_only(self):
        paths = app.openapi()["paths"]
        assert set(paths[ENDPOINT].keys()) == {"post"}

    def test_read_endpoints_are_get_only(self):
        paths = app.openapi()["paths"]
        for path in (
            READ_APPLICATION_LIST,
            READ_APPLICATION_DETAIL,
            READ_GENERATION_LIST,
            READ_GENERATION_DETAIL,
            READ_ARTIFACT_CONTENT,
        ):
            assert set(paths[path].keys()) == {"get"}, path

    def test_request_schema_is_lean(self):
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
        assert "project_id" not in props
        assert "created_by" not in props
        assert "workspace_root" not in props

    def test_generate_response_schema_completeness(self):
        post_op = app.openapi()["paths"][ENDPOINT]["post"]
        resp = post_op["responses"]["200"]["content"]["application/json"]["schema"]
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

    def test_no_workspace_leakage_in_openapi(self):
        import json
        payload = json.dumps(app.openapi())
        assert "workspace_root" not in payload
        assert "physical_path" not in payload


# =====================================================================
# B. Full HTTP generation — composite response
# =====================================================================


class TestFullGeneration:
    @pytest.mark.anyio
    async def test_full_pipeline_returns_correct_composite(
        self, client: TestClient, tmp_path
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        orchestrator = _orchestrator_for_seed(seed, agent=_RecordingAgent(result=spec))
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "e2e")
        try:
            with _override_coordinator(coordinator):
                response = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                        user_request="Build flood dispatch.",
                    ),
                    headers=ctx["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert response.status_code == status.HTTP_200_OK
        payload = response.json()

        # Application
        assert payload["application"]["project_id"] == str(seed.project.id)
        assert payload["application"]["status"] == "DRAFT"
        assert payload["application"]["source_plan_id"] == str(seed.plan.id)

        # Generation
        gen = payload["generation"]
        assert gen["status"] == "GENERATED"
        assert gen["project_id"] == str(seed.project.id)
        assert gen["source_plan_id"] == str(seed.plan.id)
        assert gen["template_id"] == str(seed.template.id)
        assert gen["technology_profile_id"] == str(seed.profile.id)
        assert gen["provider"] == "ModelBackedMockProvider"
        assert gen["model"] == "deterministic-test-model"
        assert gen["created_by"] == str(ctx["user_id"])
        assert gen["agent_version"] == "generation-specification-v1"

        # Specification summary
        summary = payload["specification_summary"]
        assert summary["module_count"] == 2
        assert summary["artifact_count"] == 6
        assert summary["application_code"] == "sample-generic-app"

        # Modules
        module_codes = {m["module_code"] for m in payload["modules"]}
        assert module_codes == {"core", "data"}

        # Artifacts
        assert len(payload["artifacts"]) == 6
        artifact_paths = {a["artifact_path"] for a in payload["artifacts"]}
        assert artifact_paths == set(ARTIFACT_MANIFEST.keys())

        # Evaluation
        assert payload["evaluation"]["success"] is True
        assert payload["evaluation"]["reproducible"] is True
        assert payload["evaluation"]["module_count"] == 2
        assert payload["evaluation"]["artifact_count"] == 6

        # Workspace never exposed
        assert "workspace" not in response.text

    @pytest.mark.anyio
    async def test_generation_persists_correct_db_row_counts(
        self, client: TestClient, tmp_path
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        orchestrator = _orchestrator_for_seed(seed, agent=_RecordingAgent(result=spec))
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "e2e")
        try:
            with _override_coordinator(coordinator):
                response = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=ctx["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert response.status_code == status.HTTP_200_OK

        async with async_session_maker() as session:
            apps = (
                await session.execute(
                    select(Application).where(
                        Application.project_id == seed.project.id
                    )
                )
            ).scalars().all()
            gens = (
                await session.execute(
                    select(ApplicationGeneration).where(
                        ApplicationGeneration.project_id == seed.project.id
                    )
                )
            ).scalars().all()
            modules = (
                await session.execute(
                    select(func.count()).select_from(ApplicationModule)
                )
            ).scalar_one()
            artifacts = (
                await session.execute(
                    select(func.count()).select_from(ApplicationArtifact)
                )
            ).scalar_one()

        assert len(apps) == 1
        assert apps[0].status == "DRAFT"
        assert len(gens) == 1
        assert gens[0].status == "GENERATED"
        assert modules == 2
        assert artifacts == 6


# =====================================================================
# C. Workspace creation and file structure
# =====================================================================


class TestWorkspaceStructure:
    @pytest.mark.anyio
    async def test_workspace_contains_all_artifacts(
        self, client: TestClient, tmp_path
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        orchestrator = _orchestrator_for_seed(seed, agent=_RecordingAgent(result=spec))
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        ws_root = str(tmp_path / "ws")
        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = ws_root
        try:
            with _override_coordinator(coordinator):
                response = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=ctx["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert response.status_code == status.HTTP_200_OK
        payload = response.json()
        gen_id = payload["generation"]["id"]
        project_id = str(seed.project.id)

        ws = _workspace_for(ws_root, project_id, gen_id)
        assert ws.exists()
        assert ws.is_dir()

        written_files = sorted(
            str(p.relative_to(ws)).replace("\\", "/")
            for p in ws.rglob("*")
            if p.is_file()
        )
        expected_paths = sorted(ARTIFACT_MANIFEST.keys())
        assert written_files == expected_paths

    @pytest.mark.anyio
    async def test_artifact_content_matches_renderer_output(
        self, client: TestClient, tmp_path
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        orchestrator = _orchestrator_for_seed(seed, agent=_RecordingAgent(result=spec))
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        ws_root = str(tmp_path / "ws")
        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = ws_root
        try:
            with _override_coordinator(coordinator):
                response = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=ctx["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert response.status_code == status.HTTP_200_OK
        payload = response.json()
        gen_id = payload["generation"]["id"]
        project_id = str(seed.project.id)
        ws = _workspace_for(ws_root, project_id, gen_id)

        for artifact in payload["artifacts"]:
            rel = artifact["artifact_path"]
            expected_content = ARTIFACT_MANIFEST[rel]
            file_content = ws.joinpath(*rel.split("/")).read_text(encoding="utf-8")
            assert file_content == expected_content
            expected_sha = hashlib.sha256(expected_content.encode("utf-8")).hexdigest()
            assert artifact["sha256"] == expected_sha


# =====================================================================
# D. Read API round-trip
# =====================================================================


class TestReadApiRoundTrip:
    @pytest.mark.anyio
    async def test_application_list_and_detail_roundtrip(
        self, client: TestClient, tmp_path
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        orchestrator = _orchestrator_for_seed(seed, agent=_RecordingAgent(result=spec))
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "e2e")
        try:
            with _override_coordinator(coordinator):
                gen_resp = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=ctx["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert gen_resp.status_code == status.HTTP_200_OK
        gen_payload = gen_resp.json()
        app_id = gen_payload["application"]["id"]
        gen_id = gen_payload["generation"]["id"]
        pid = seed.project.id

        # Application list
        list_resp = client.get(
            READ_APPLICATION_LIST.format(project_id=pid),
            headers=ctx["headers"],
        )
        assert list_resp.status_code == status.HTTP_200_OK
        assert len(list_resp.json()) == 1
        assert list_resp.json()[0]["id"] == app_id

        # Application detail
        detail_resp = client.get(
            READ_APPLICATION_DETAIL.format(project_id=pid, application_id=app_id),
            headers=ctx["headers"],
        )
        assert detail_resp.status_code == status.HTTP_200_OK
        assert detail_resp.json()["name"] != ""
        assert detail_resp.json()["project_id"] == str(pid)

        # Generation list
        gen_list_resp = client.get(
            READ_GENERATION_LIST.format(project_id=pid, application_id=app_id),
            headers=ctx["headers"],
        )
        assert gen_list_resp.status_code == status.HTTP_200_OK
        assert len(gen_list_resp.json()) == 1
        assert gen_list_resp.json()[0]["id"] == gen_id
        assert gen_list_resp.json()[0]["status"] == "GENERATED"

        # Generation detail
        gen_detail_resp = client.get(
            READ_GENERATION_DETAIL.format(
                project_id=pid, application_id=app_id, generation_id=gen_id
            ),
            headers=ctx["headers"],
        )
        assert gen_detail_resp.status_code == status.HTTP_200_OK
        body = gen_detail_resp.json()
        assert body["generation"]["id"] == gen_id
        assert body["application"]["id"] == app_id
        assert body["specification_summary"]["module_count"] == 2
        assert body["specification_summary"]["artifact_count"] == 6
        assert len(body["modules"]) == 2
        assert len(body["artifacts"]) == 6


# =====================================================================
# E. Artifact content API round-trip
# =====================================================================


class TestArtifactContentRoundTrip:
    @pytest.mark.anyio
    async def test_every_artifact_content_matches_sha256(
        self, client: TestClient, isolated_workspace
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        orchestrator = _orchestrator_for_seed(seed, agent=_RecordingAgent(result=spec))
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        with _override_coordinator(coordinator):
            gen_resp = client.post(
                _url(seed.project.id),
                json=_body(
                    source_plan_id=str(seed.plan.id),
                    template_id=str(seed.template.id),
                    technology_profile_id=str(seed.profile.id),
                ),
                headers=ctx["headers"],
            )

        assert gen_resp.status_code == status.HTTP_200_OK
        gen_payload = gen_resp.json()
        app_id = gen_payload["application"]["id"]
        gen_id = gen_payload["generation"]["id"]
        pid = seed.project.id

        # On-disk contents are also consistent with what was scaffolded.
        ws = _workspace_for(str(isolated_workspace), str(pid), gen_id)
        assert ws.is_dir()

        for artifact in gen_payload["artifacts"]:
            content_url = _artifact_content_url(
                pid,
                uuid.UUID(app_id),
                uuid.UUID(gen_id),
                uuid.UUID(artifact["id"]),
            )
            resp = client.get(content_url, headers=ctx["headers"])
            assert resp.status_code == status.HTTP_200_OK, (
                f"Content read failed for {artifact['artifact_path']}"
            )
            body = resp.json()
            expected_content = ARTIFACT_MANIFEST[artifact["artifact_path"]]
            assert body["content"] == expected_content
            expected_sha = hashlib.sha256(
                expected_content.encode("utf-8")
            ).hexdigest()
            assert body["sha256"] == expected_sha
            assert body["size"] == len(expected_content.encode("utf-8"))
            assert body["artifact_path"] == artifact["artifact_path"]
            # On-disk content matches what the API just served.
            on_disk = ws.joinpath(*artifact["artifact_path"].split("/")).read_bytes()
            assert on_disk == expected_content.encode("utf-8")
            # Physical placement never exposed
            assert "workspace_root" not in body
            assert "physical_path" not in body


# =====================================================================
# F. Request security (422 on forbidden fields)
# =====================================================================


class TestRequestSecurity:
    @pytest.mark.anyio
    async def test_workspace_root_rejected(self, client: TestClient, tmp_path):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        body = _body(
            source_plan_id=str(seed.plan.id),
            template_id=str(seed.template.id),
            technology_profile_id=str(seed.profile.id),
            workspace_root="/tmp/evil",
        )
        # workspace_root is not a field in the schema, so this should 422
        resp = client.post(
            _url(seed.project.id),
            json=body,
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    @pytest.mark.anyio
    async def test_created_by_rejected(self, client: TestClient, tmp_path):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        body = _body(
            source_plan_id=str(seed.plan.id),
            template_id=str(seed.template.id),
            technology_profile_id=str(seed.profile.id),
            created_by=str(uuid.uuid4()),
        )
        resp = client.post(
            _url(seed.project.id),
            json=body,
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    @pytest.mark.anyio
    async def test_project_id_in_body_rejected(self, client: TestClient, tmp_path):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        body = _body(
            source_plan_id=str(seed.plan.id),
            template_id=str(seed.template.id),
            technology_profile_id=str(seed.profile.id),
            project_id=str(seed.project.id),
        )
        resp = client.post(
            _url(seed.project.id),
            json=body,
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY


# =====================================================================
# G. Project isolation
# =====================================================================


class TestProjectIsolation:
    @pytest.mark.anyio
    async def test_cross_project_read_is_404(
        self, client: TestClient, tmp_path
    ):
        # Generate in project A
        ctx_a = await _seed_e2e(client, suffix="a")
        seed_a = ctx_a["seed"]
        spec_a = _db_aligned_specification(
            seed_a.plan, seed_a.template, seed_a.profile
        )
        orch_a = _orchestrator_for_seed(seed_a, agent=_RecordingAgent(result=spec_a))
        coord_a = ApplicationGenerationCoordinator(orchestrator=orch_a)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "iso")
        try:
            with _override_coordinator(coord_a):
                gen_resp = client.post(
                    _url(seed_a.project.id),
                    json=_body(
                        source_plan_id=str(seed_a.plan.id),
                        template_id=str(seed_a.template.id),
                        technology_profile_id=str(seed_a.profile.id),
                    ),
                    headers=ctx_a["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert gen_resp.status_code == status.HTTP_200_OK
        app_id_a = gen_resp.json()["application"]["id"]
        gen_id_a = gen_resp.json()["generation"]["id"]

        # Seed project B
        ctx_b = await _seed_e2e(client, suffix="b")
        seed_b = ctx_b["seed"]
        pid_b = seed_b.project.id

        # Cross-project application read is 404
        resp = client.get(
            READ_APPLICATION_DETAIL.format(project_id=pid_b, application_id=app_id_a),
            headers=ctx_b["headers"],
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

        # Cross-project generation detail is 404
        resp = client.get(
            READ_GENERATION_DETAIL.format(
                project_id=pid_b,
                application_id=app_id_a,
                generation_id=gen_id_a,
            ),
            headers=ctx_b["headers"],
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

        # Cross-project artifact content is 404
        for art in gen_resp.json()["artifacts"]:
            content_url = _artifact_content_url(
                pid_b,
                uuid.UUID(app_id_a),
                uuid.UUID(gen_id_a),
                uuid.UUID(art["id"]),
            )
            resp = client.get(content_url, headers=ctx_b["headers"])
            assert resp.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.anyio
    async def test_project_a_data_never_in_project_b_list(
        self, client: TestClient, tmp_path
    ):
        # Generate in project A
        ctx_a = await _seed_e2e(client, suffix="iso-a")
        seed_a = ctx_a["seed"]
        spec_a = _db_aligned_specification(
            seed_a.plan, seed_a.template, seed_a.profile
        )
        orch_a = _orchestrator_for_seed(seed_a, agent=_RecordingAgent(result=spec_a))
        coord_a = ApplicationGenerationCoordinator(orchestrator=orch_a)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "iso2")
        try:
            with _override_coordinator(coord_a):
                client.post(
                    _url(seed_a.project.id),
                    json=_body(
                        source_plan_id=str(seed_a.plan.id),
                        template_id=str(seed_a.template.id),
                        technology_profile_id=str(seed_a.profile.id),
                    ),
                    headers=ctx_a["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        # Seed project B (empty)
        ctx_b = await _seed_e2e(client, suffix="iso-b")
        pid_b = ctx_b["seed"].project.id

        # B's application list is empty
        list_resp = client.get(
            READ_APPLICATION_LIST.format(project_id=pid_b),
            headers=ctx_b["headers"],
        )
        assert list_resp.status_code == status.HTTP_200_OK
        assert list_resp.json() == []


# =====================================================================
# H. Failure recovery
# =====================================================================


class TestFailureRecovery:
    # H1. Provider failure -> 502, no rows persisted
    @pytest.mark.anyio
    async def test_provider_failure_returns_502_with_no_rows(
        self, client: TestClient, tmp_path
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        agent = _RaisingAgent(GenerationProviderError("LLM connection refused"))
        orchestrator = _orchestrator_for_seed(seed, agent=agent)
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        original_root = settings.WORKSPACE_ROOT
        ws_root = str(tmp_path / "fail")
        settings.WORKSPACE_ROOT = ws_root
        try:
            with _override_coordinator(coordinator):
                response = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=ctx["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert response.status_code == status.HTTP_502_BAD_GATEWAY
        assert "detail" in response.json()
        # No internal details leaked
        assert "LLM connection refused" not in response.json()["detail"]

        # No rows persisted
        async with async_session_maker() as session:
            app_count = (
                await session.execute(
                    select(func.count()).select_from(Application)
                )
            ).scalar_one()
            gen_count = (
                await session.execute(
                    select(func.count()).select_from(ApplicationGeneration)
                )
            ).scalar_one()

        assert app_count == 0
        assert gen_count == 0

        # No workspace directory
        assert not Path(ws_root).exists()

    # H2. Validation gate failure -> 400, no rows, scrubbed detail
    @pytest.mark.anyio
    async def test_validation_gate_failure_returns_400_with_no_rows(
        self, client: TestClient, tmp_path
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        validator = _RecordingValidator(
            result=ValidationResult(
                valid=False,
                errors=["task code TASK-99 not found in source plan"],
            )
        )
        orchestrator = _orchestrator_for_seed(
            seed,
            agent=_RecordingAgent(result=spec),
            validator=validator,
        )
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        original_root = settings.WORKSPACE_ROOT
        ws_root = str(tmp_path / "valfail")
        settings.WORKSPACE_ROOT = ws_root
        try:
            with _override_coordinator(coordinator):
                response = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=ctx["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        detail = response.json()["detail"]
        assert detail == "Generation specification did not pass validation."
        # No internal error details leaked
        assert "TASK-99" not in detail

        # Validator was invoked
        assert validator.calls == 1

        # No rows persisted
        async with async_session_maker() as session:
            app_count = (
                await session.execute(
                    select(func.count()).select_from(Application)
                )
            ).scalar_one()
            gen_count = (
                await session.execute(
                    select(func.count()).select_from(ApplicationGeneration)
                )
            ).scalar_one()

        assert app_count == 0
        assert gen_count == 0
        assert not Path(ws_root).exists()

    # H3. Collision -> 409, FAILED generation recorded, scrubbed error
    @pytest.mark.anyio
    async def test_collision_returns_409_with_failed_generation(
        self, client: TestClient, tmp_path
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        orchestrator = _orchestrator_for_seed(seed, agent=_RecordingAgent(result=spec))
        colliding_coordinator = ApplicationGenerationCoordinator(
            orchestrator=orchestrator,
            engine=_CollidingEngine(StaticTextRenderer()),
        )

        original_root = settings.WORKSPACE_ROOT
        ws_root = str(tmp_path / "collision")
        settings.WORKSPACE_ROOT = ws_root
        try:
            with _override_coordinator(colliding_coordinator):
                response = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=ctx["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert response.status_code == status.HTTP_409_CONFLICT
        assert response.json()["detail"] == (
            "A generated artifact destination already exists."
        )

        # FAILED generation recorded
        async with async_session_maker() as session:
            gens = (
                await session.execute(
                    select(ApplicationGeneration).where(
                        ApplicationGeneration.project_id == seed.project.id
                    )
                )
            ).scalars().all()
            assert len(gens) == 1
            failed_gen = gens[0]
            assert failed_gen.status == "FAILED"
            # Error message scrubbed (no internal detail)
            assert failed_gen.error_message != ""
            assert "LLM" not in (failed_gen.error_message or "")
            assert "traceback" not in (failed_gen.error_message or "").lower()

    # H4. Subsequent success after failure
    @pytest.mark.anyio
    async def test_generation_succeeds_after_previous_failure(
        self, client: TestClient, tmp_path
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)

        # First attempt: collision inside the lifecycle -> FAILED row recorded.
        fail_agent = _RecordingAgent(result=spec)
        fail_orch = _orchestrator_for_seed(seed, agent=fail_agent)
        fail_coord = ApplicationGenerationCoordinator(
            orchestrator=fail_orch,
            engine=_CollidingEngine(StaticTextRenderer()),
        )

        original_root = settings.WORKSPACE_ROOT
        ws_root = str(tmp_path / "recovery")
        settings.WORKSPACE_ROOT = ws_root
        try:
            with _override_coordinator(fail_coord):
                fail_resp = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=ctx["headers"],
                )
            assert fail_resp.status_code == status.HTTP_409_CONFLICT

            # Second attempt: success
            ok_agent = _RecordingAgent(result=spec)
            ok_orch = _orchestrator_for_seed(seed, agent=ok_agent)
            ok_coord = ApplicationGenerationCoordinator(orchestrator=ok_orch)
            with _override_coordinator(ok_coord):
                ok_resp = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=ctx["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert ok_resp.status_code == status.HTTP_200_OK
        payload = ok_resp.json()
        assert payload["generation"]["status"] == "GENERATED"
        assert payload["evaluation"]["success"] is True

        # Both records visible: the failed attempt is observed, the healthy
        # attempt recovered.
        async with async_session_maker() as session:
            gens = (
                await session.execute(
                    select(ApplicationGeneration).where(
                        ApplicationGeneration.project_id == seed.project.id
                    )
                )
            ).scalars().all()
            statuses = {g.status for g in gens}
            assert statuses == {"FAILED", "GENERATED"}

            # The FAILED attempt is observable through the read API and did
            # not poison the recovered generation.
            applications = (
                await session.execute(
                    select(Application).where(
                        Application.project_id == seed.project.id
                    )
                )
            ).scalars().all()
            assert len(applications) == 1
            assert applications[0].status == "DRAFT"


# =====================================================================
# I. DTO safety
# =====================================================================


class TestDtoSafety:
    @pytest.mark.anyio
    async def test_no_workspace_or_path_in_any_response(
        self, client: TestClient, tmp_path
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        orchestrator = _orchestrator_for_seed(seed, agent=_RecordingAgent(result=spec))
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "safety")
        try:
            with _override_coordinator(coordinator):
                gen_resp = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=ctx["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert gen_resp.status_code == status.HTTP_200_OK
        pid = seed.project.id
        app_id = gen_resp.json()["application"]["id"]
        gen_id = gen_resp.json()["generation"]["id"]

        urls = [
            READ_APPLICATION_LIST.format(project_id=pid),
            READ_APPLICATION_DETAIL.format(project_id=pid, application_id=app_id),
            READ_GENERATION_LIST.format(project_id=pid, application_id=app_id),
            READ_GENERATION_DETAIL.format(
                project_id=pid, application_id=app_id, generation_id=gen_id
            ),
        ]
        for url in urls:
            resp = client.get(url, headers=ctx["headers"])
            assert resp.status_code == status.HTTP_200_OK
            text = resp.text.lower()
            assert "workspace_root" not in text
            assert "workspace" not in text
            assert "physical_path" not in text

    @pytest.mark.anyio
    async def test_generation_detail_has_no_content_or_raw_spec(
        self, client: TestClient, tmp_path
    ):
        ctx = await _seed_e2e(client)
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        orchestrator = _orchestrator_for_seed(seed, agent=_RecordingAgent(result=spec))
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)

        original_root = settings.WORKSPACE_ROOT
        settings.WORKSPACE_ROOT = str(tmp_path / "safety2")
        try:
            with _override_coordinator(coordinator):
                gen_resp = client.post(
                    _url(seed.project.id),
                    json=_body(
                        source_plan_id=str(seed.plan.id),
                        template_id=str(seed.template.id),
                        technology_profile_id=str(seed.profile.id),
                    ),
                    headers=ctx["headers"],
                )
        finally:
            settings.WORKSPACE_ROOT = original_root

        assert gen_resp.status_code == status.HTTP_200_OK
        pid = seed.project.id
        app_id = gen_resp.json()["application"]["id"]
        gen_id = gen_resp.json()["generation"]["id"]

        detail_resp = client.get(
            READ_GENERATION_DETAIL.format(
                project_id=pid, application_id=app_id, generation_id=gen_id
            ),
            headers=ctx["headers"],
        )
        body = detail_resp.json()
        assert "input_snapshot" not in body.get("generation", {})
        assert "specification" not in body.get("generation", {})
        for artifact in body.get("artifacts", []):
            assert "content" not in artifact
            assert "contents" not in artifact


# =====================================================================
# J. Workspace tampering (defense-in-depth)
# =====================================================================


class TestWorkspaceTampering:
    async def _generate(self, client, ctx, isolated_workspace):
        seed = ctx["seed"]
        spec = _db_aligned_specification(seed.plan, seed.template, seed.profile)
        orchestrator = _orchestrator_for_seed(seed, agent=_RecordingAgent(result=spec))
        coordinator = ApplicationGenerationCoordinator(orchestrator=orchestrator)
        with _override_coordinator(coordinator):
            gen_resp = client.post(
                _url(seed.project.id),
                json=_body(
                    source_plan_id=str(seed.plan.id),
                    template_id=str(seed.template.id),
                    technology_profile_id=str(seed.profile.id),
                ),
                headers=ctx["headers"],
            )
        assert gen_resp.status_code == status.HTTP_200_OK
        payload = gen_resp.json()
        return {
            "app_id": payload["application"]["id"],
            "gen_id": payload["generation"]["id"],
            "pid": seed.project.id,
            "artifacts": payload["artifacts"],
            "ws": _workspace_for(
                str(isolated_workspace),
                str(seed.project.id),
                payload["generation"]["id"],
            ),
        }

    def _content_url(self, data, artifact):
        return _artifact_content_url(
            data["pid"],
            uuid.UUID(data["app_id"]),
            uuid.UUID(data["gen_id"]),
            uuid.UUID(artifact["id"]),
        )

    @pytest.mark.anyio
    async def test_tampered_binary_file_returns_415(
        self, client: TestClient, isolated_workspace
    ):
        ctx = await _seed_e2e(client)
        data = await self._generate(client, ctx, isolated_workspace)
        first_art = data["artifacts"][0]
        target = data["ws"].joinpath(*first_art["artifact_path"].split("/"))
        target.write_bytes(bytes(range(256)))

        resp = client.get(self._content_url(data, first_art), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_415_UNSUPPORTED_MEDIA_TYPE

    @pytest.mark.anyio
    async def test_tampered_oversized_file_returns_413(
        self, client: TestClient, isolated_workspace
    ):
        ctx = await _seed_e2e(client)
        data = await self._generate(client, ctx, isolated_workspace)
        first_art = data["artifacts"][0]
        target = data["ws"].joinpath(*first_art["artifact_path"].split("/"))
        target.write_bytes(b"e" * (int(settings.ARTIFACT_CONTENT_MAX_BYTES) + 1))

        resp = client.get(self._content_url(data, first_art), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_413_CONTENT_TOO_LARGE

    @pytest.mark.anyio
    async def test_tampered_link_escaping_workspace_returns_422(
        self, client: TestClient, isolated_workspace, tmp_path
    ):
        ctx = await _seed_e2e(client)
        data = await self._generate(client, ctx, isolated_workspace)

        # Replace the "tests" directory with a junction/symlink escaping the
        # workspace; the persisted artifact "tests/test_core.py" now resolves
        # through a link.
        outside = tmp_path / "hidden-outside"
        outside.mkdir(exist_ok=True)
        (outside / "test_core.py").write_text("attacker content")
        _tamper_directory_link(data["ws"], "tests", outside)

        artifact = next(
            a for a in data["artifacts"]
            if a["artifact_path"] == "tests/test_core.py"
        )
        resp = client.get(self._content_url(data, artifact), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        assert resp.json()["detail"] == "The artifact path cannot be inspected."
        assert "hidden-outside" not in resp.text


# =====================================================================
# K. Alembic head integrity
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
