"""
Sprint 6.5 — Artifact Content Read API tests.

End-to-end (TestClient + local DB + real workspace dir) coverage of:

  A.  Content reads: payload + metadata integrity, XSS text served literally,
      Unicode round-trip, every project role may inspect.
  B.  Error mapping: 404 (missing row / missing file / wrong generation /
      wrong application / cross-project), 413 (oversized), 415 (binary /
      directory), 422 (unsafe persisted path), 502 (scrubbed fallback).
  C.  Error scrubbing: status details are fixed, path-free strings; the
      workspace location never reaches the response.
  D.  Read-only semantics: GET leaves the datastore and workspace untouched.

Every test points ``settings.WORKSPACE_ROOT`` at a fresh temp directory, so
nothing is ever written outside the temporary workspace.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.config import settings
from app.db.session import async_session_maker
from app.models.application import Application, ApplicationArtifact
from app.models.application_generation import ApplicationGeneration
from app.repositories.application import ApplicationRepository
from app.repositories.application_generation import ApplicationGenerationRepository
from app.services.artifact_content import (
    application_artifact_content_service,
)

from tests.test_sprint6_2_generation_api_endpoint import _build_full_project
from tests.test_sprint6_3_application_generation_read_api import (
    _login_ctx,
    _url_artifact_content,
)

settings.LLM_PROVIDER = "mock"

ARTIFACT_PATH = "core/main.py"
PROJECT_PATH_TEMPLATE = "project-{project_id}"
GENERATION_PATH_TEMPLATE = "generation-{generation_id}"


# ---------------------------------------------------------------------------
# Fixtures + seeding helpers
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _isolated_workspace(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "WORKSPACE_ROOT", str(tmp_path / "ws"))
    yield Path(settings.WORKSPACE_ROOT)


async def _seed_with_artifact(
    session,
    *,
    seed,
    user_id: uuid.UUID,
    artifact_path: str = ARTIFACT_PATH,
    generation_id: uuid.UUID | None = None,
) -> dict:
    app_repo = ApplicationRepository()
    gen_repo = ApplicationGenerationRepository()

    application = await app_repo.create(
        session,
        project_id=seed.project.id,
        source_plan_id=seed.plan.id,
        name="Inspection Application",
        description="Deterministic inspection fixture.",
        created_by=user_id,
    )
    generation = await gen_repo.create(
        session,
        id=generation_id,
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
    updated = await gen_repo.update(
        session,
        generation,
        status="GENERATED",
        completed_at=datetime.now(timezone.utc),
    )
    module = await app_repo.create_module(
        session,
        application_id=application.id,
        module_code="core",
        name="Core Business Logic",
        module_type="BACKEND",
    )
    artifact = await app_repo.create_artifact(
        session,
        application_id=application.id,
        generation_id=updated.id,
        module_id=module.id,
        artifact_path=artifact_path,
        artifact_type="SOURCE",
        status="GENERATED",
        size=0,
        sha256="",
    )
    await session.commit()
    return {
        "project_id": str(seed.project.id),
        "application_id": str(application.id),
        "generation_id": str(updated.id),
        "artifact_id": str(artifact.id),
    }


async def _seed_project(
    client: TestClient,
    *,
    role: str = "OWNER",
    artifact_path: str = ARTIFACT_PATH,
    suffix: str = "",
) -> dict:
    context = _login_ctx(client)
    async with async_session_maker() as session:
        seed = await _build_full_project(
            session,
            user_id=context["user_id"],
            role=role,
            suffix=suffix,
        )
        data = await _seed_with_artifact(
            session,
            seed=seed,
            user_id=context["user_id"],
            artifact_path=artifact_path,
        )
    context.update(data)
    return context


def _workspace_dir(ws_root, project_id, generation_id) -> Path:
    return (
        Path(ws_root)
        / PROJECT_PATH_TEMPLATE.format(project_id=project_id)
        / GENERATION_PATH_TEMPLATE.format(generation_id=generation_id)
    )


def _write_payload(ctx: dict, rel: str, data: bytes, ws_root) -> Path:
    ws = _workspace_dir(ws_root, ctx["project_id"], ctx["generation_id"])
    target = ws.joinpath(*rel.split("/"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def _url(ctx: dict) -> str:
    return _url_artifact_content(
        uuid.UUID(ctx["project_id"]),
        uuid.UUID(ctx["application_id"]),
        uuid.UUID(ctx["generation_id"]),
        uuid.UUID(ctx["artifact_id"]),
    )


# ===========================================================================
# A. Content reads (happy path)
# ===========================================================================

class TestContentReads:
    @pytest.mark.anyio
    async def test_returns_payload_with_intact_metadata(
        self, client: TestClient, _isolated_workspace
    ):
        ctx = await _seed_project(client)
        content = "def run():\n    return 'ok'\n"
        _write_payload(ctx, ARTIFACT_PATH, content.encode("utf-8"), _isolated_workspace)

        resp = client.get(_url(ctx), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_200_OK
        body = resp.json()
        assert body["id"] == ctx["artifact_id"]
        assert body["application_id"] == ctx["application_id"]
        assert body["generation_id"] == ctx["generation_id"]
        assert body["module_id"] is not None
        assert body["artifact_path"] == ARTIFACT_PATH
        assert body["artifact_type"] == "SOURCE"
        assert body["content"] == content
        assert body["size"] == len(content.encode("utf-8"))
        assert body["sha256"] == hashlib.sha256(content.encode("utf-8")).hexdigest()
        # Physical placement is never exposed.
        assert "workspace_root" not in body
        assert "physical_path" not in body

    @pytest.mark.anyio
    async def test_xss_script_payload_is_literal_text(
        self, client: TestClient, _isolated_workspace
    ):
        ctx = await _seed_project(client)
        xss = '<script>alert("xss")</script>\n<body onload="evil()">\n'
        _write_payload(ctx, ARTIFACT_PATH, xss.encode("utf-8"), _isolated_workspace)

        resp = client.get(_url(ctx), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_200_OK
        assert resp.json()["content"] == xss

    @pytest.mark.anyio
    async def test_unicode_payload_roundtrip(
        self, client: TestClient, _isolated_workspace
    ):
        ctx = await _seed_project(client)
        content = "# héllo — ナイス 🚀\nкафедра\n"
        _write_payload(ctx, ARTIFACT_PATH, content.encode("utf-8"), _isolated_workspace)

        resp = client.get(_url(ctx), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_200_OK
        assert resp.json()["content"] == content

    @pytest.mark.anyio
    async def test_explicit_generation_id_resolves_workspace_directory(
        self, client: TestClient, _isolated_workspace
    ):
        explicit_gid = uuid.uuid4()
        context = _login_ctx(client)
        async with async_session_maker() as session:
            seed = await _build_full_project(
                session, user_id=context["user_id"], role="OWNER"
            )
            data = await _seed_with_artifact(
                session,
                seed=seed,
                user_id=context["user_id"],
                generation_id=explicit_gid,
            )
        context.update(data)
        assert context["generation_id"] == str(explicit_gid)

        content = "generation-suffixed.py"
        _write_payload(context, ARTIFACT_PATH, content.encode("utf-8"), _isolated_workspace)

        resp = client.get(_url(context), headers=context["headers"])
        assert resp.status_code == status.HTTP_200_OK
        assert resp.json()["content"] == content

    @pytest.mark.parametrize(
        "role", ["OWNER", "MANAGER", "DEVELOPER", "RESEARCHER", "REVIEWER"]
    )
    @pytest.mark.anyio
    async def test_all_project_roles_may_inspect(
        self, client: TestClient, _isolated_workspace, role: str
    ):
        ctx = await _seed_project(client, role=role)
        payload = "allowed"
        _write_payload(ctx, ARTIFACT_PATH, payload.encode("utf-8"), _isolated_workspace)

        resp = client.get(_url(ctx), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_200_OK
        assert resp.json()["content"] == payload


# ===========================================================================
# B. Error mapping
# ===========================================================================

class TestContentErrors:
    @pytest.mark.anyio
    async def test_missing_artifact_id_404(
        self, client: TestClient, _isolated_workspace
    ):
        ctx = await _seed_project(client)
        _write_payload(ctx, ARTIFACT_PATH, b"x", _isolated_workspace)
        url = _url_artifact_content(
            uuid.UUID(ctx["project_id"]),
            uuid.UUID(ctx["application_id"]),
            uuid.UUID(ctx["generation_id"]),
            uuid.uuid4(),
        )
        resp = client.get(url, headers=ctx["headers"])
        assert resp.status_code == status.HTTP_404_NOT_FOUND
        assert resp.json()["detail"] == "Artifact content not found."

    @pytest.mark.anyio
    async def test_file_missing_on_disk_404(
        self, client: TestClient, _isolated_workspace
    ):
        ctx = await _seed_project(client)
        assert not _workspace_dir(
            _isolated_workspace, ctx["project_id"], ctx["generation_id"]
        ).exists()
        resp = client.get(_url(ctx), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_404_NOT_FOUND
        assert resp.json()["detail"] == "Artifact content not found."

    @pytest.mark.anyio
    async def test_wrong_generation_404(
        self, client: TestClient, _isolated_workspace
    ):
        ctx = await _seed_project(client)
        _write_payload(ctx, ARTIFACT_PATH, b"x", _isolated_workspace)
        url = _url_artifact_content(
            uuid.UUID(ctx["project_id"]),
            uuid.UUID(ctx["application_id"]),
            uuid.uuid4(),
            uuid.UUID(ctx["artifact_id"]),
        )
        resp = client.get(url, headers=ctx["headers"])
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.anyio
    async def test_wrong_application_404(
        self, client: TestClient, _isolated_workspace
    ):
        ctx_a = await _seed_project(client, suffix="a")
        _write_payload(ctx_a, ARTIFACT_PATH, b"from-a", _isolated_workspace)
        ctx_b = await _seed_project(client, suffix="b")
        _write_payload(ctx_b, ARTIFACT_PATH, b"from-b", _isolated_workspace)

        # Generation/artifact of app B requested through app A's path.
        url = _url_artifact_content(
            uuid.UUID(ctx_a["project_id"]),
            uuid.UUID(ctx_a["application_id"]),
            uuid.UUID(ctx_b["generation_id"]),
            uuid.UUID(ctx_b["artifact_id"]),
        )
        resp = client.get(url, headers=ctx_a["headers"])
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.anyio
    async def test_cross_project_404(
        self, client: TestClient, _isolated_workspace
    ):
        ctx_a = await _seed_project(client, suffix="first")
        _write_payload(ctx_a, ARTIFACT_PATH, b"project-a", _isolated_workspace)
        ctx_b = await _seed_project(client, suffix="second")
        _write_payload(ctx_b, ARTIFACT_PATH, b"project-b", _isolated_workspace)

        # B's artifact requested through A's project path.
        url = _url_artifact_content(
            uuid.UUID(ctx_a["project_id"]),
            uuid.UUID(ctx_b["application_id"]),
            uuid.UUID(ctx_b["generation_id"]),
            uuid.UUID(ctx_b["artifact_id"]),
        )
        resp = client.get(url, headers=ctx_a["headers"])
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.anyio
    async def test_directory_path_415(self, client: TestClient, _isolated_workspace):
        ctx = await _seed_project(client, artifact_path="config")
        ws = _workspace_dir(_isolated_workspace, ctx["project_id"], ctx["generation_id"])
        (ws / "config").mkdir(parents=True, exist_ok=True)
        resp = client.get(_url(ctx), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_415_UNSUPPORTED_MEDIA_TYPE
        assert resp.json()["detail"] == (
            "The artifact payload is not readable as text."
        )

    @pytest.mark.anyio
    async def test_binary_payload_415(self, client: TestClient, _isolated_workspace):
        ctx = await _seed_project(client)
        _write_payload(ctx, ARTIFACT_PATH, bytes(range(256)), _isolated_workspace)
        resp = client.get(_url(ctx), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_415_UNSUPPORTED_MEDIA_TYPE

    @pytest.mark.anyio
    async def test_oversized_payload_413(self, client: TestClient, _isolated_workspace):
        ctx = await _seed_project(client)
        _write_payload(
            ctx, ARTIFACT_PATH, b"e" * (int(settings.ARTIFACT_CONTENT_MAX_BYTES) + 1),
            _isolated_workspace,
        )
        resp = client.get(_url(ctx), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_413_CONTENT_TOO_LARGE
        assert resp.json()["detail"] == (
            "The artifact payload exceeds the inspection size limit."
        )

    @pytest.mark.anyio
    async def test_unsafe_persisted_path_422(
        self, client: TestClient, _isolated_workspace
    ):
        ctx = await _seed_project(client, artifact_path="../secret.txt")
        outside = Path(_isolated_workspace) / ".." / "secret.txt"
        outside.parent.mkdir(parents=True, exist_ok=True)
        outside.write_bytes(b"secret")
        resp = client.get(_url(ctx), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
        assert resp.json()["detail"] == "The artifact path cannot be inspected."

    @pytest.mark.anyio
    async def test_unexpected_failure_is_scrubbed_502(
        self, client: TestClient, _isolated_workspace, monkeypatch
    ):
        ctx = await _seed_project(client)
        _write_payload(ctx, ARTIFACT_PATH, b"x", _isolated_workspace)

        async def _boom(*args, **kwargs):
            raise RuntimeError("top secret internal detail at /C:/tmp/...")

        monkeypatch.setattr(
            application_artifact_content_service, "get_artifact_content", _boom
        )
        resp = client.get(_url(ctx), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_502_BAD_GATEWAY
        detail = resp.json()["detail"]
        assert detail == "The artifact payload could not be read."
        assert "/C:/tmp/" not in detail
        assert "top secret" not in detail


# ===========================================================================
# C. Error scrubbing
# ===========================================================================

class TestErrorScrubbing:
    @pytest.mark.anyio
    async def test_404_detail_never_leaks_physical_location(
        self, client: TestClient, _isolated_workspace
    ):
        ctx = await _seed_project(client)
        url = _url(ctx)
        resp = client.get(url, headers=ctx["headers"])
        assert resp.status_code == status.HTTP_404_NOT_FOUND
        raw = resp.text
        assert str(_isolated_workspace) not in raw
        assert "project-" not in raw
        assert "generation-" not in raw
        assert "workspace" not in raw.casefold()

    @pytest.mark.anyio
    async def test_status_details_are_fixed_strings(
        self, client: TestClient, _isolated_workspace
    ):
        ctx = await _seed_project(client)
        _write_payload(ctx, ARTIFACT_PATH, b"t to be replaced", _isolated_workspace)
        missing_url = _url_artifact_content(
            uuid.UUID(ctx["project_id"]),
            uuid.UUID(ctx["application_id"]),
            uuid.UUID(ctx["generation_id"]),
            uuid.uuid4(),
        )
        assert client.get(missing_url, headers=ctx["headers"]).json()["detail"] == (
            "Artifact content not found."
        )

        _write_payload(
            ctx,
            ARTIFACT_PATH,
            b"e" * (int(settings.ARTIFACT_CONTENT_MAX_BYTES) + 1),
            _isolated_workspace,
        )
        assert client.get(_url(ctx), headers=ctx["headers"]).json()["detail"] == (
            "The artifact payload exceeds the inspection size limit."
        )

        ctx_bin = await _seed_project(client, suffix="bin")
        _write_payload(ctx_bin, ARTIFACT_PATH, b"\xff\x00\x01", _isolated_workspace)
        assert client.get(_url(ctx_bin), headers=ctx_bin["headers"]).json()[
            "detail"
        ] == "The artifact payload is not readable as text."


# ===========================================================================
# D. Read-only semantics
# ===========================================================================

class TestReadOnlySemantics:
    @pytest.mark.anyio
    async def test_get_never_mutates_datastore_or_workspace(
        self, client: TestClient, _isolated_workspace
    ):
        ctx = await _seed_project(client)
        target = _write_payload(
            ctx, ARTIFACT_PATH, b"stable-payload", _isolated_workspace
        )
        before_bytes = target.read_bytes()

        async with async_session_maker() as session:
            artifacts_before = (await session.execute(
                select(func.count()).select_from(ApplicationArtifact)
            )).scalar_one()
            generations_before = (await session.execute(
                select(func.count()).select_from(ApplicationGeneration)
            )).scalar_one()
            apps_before = (await session.execute(
                select(func.count()).select_from(Application)
            )).scalar_one()

        resp = client.get(_url(ctx), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_200_OK

        async with async_session_maker() as session:
            artifacts_after = (await session.execute(
                select(func.count()).select_from(ApplicationArtifact)
            )).scalar_one()
            generations_after = (await session.execute(
                select(func.count()).select_from(ApplicationGeneration)
            )).scalar_one()
            apps_after = (await session.execute(
                select(func.count()).select_from(Application)
            )).scalar_one()
            artifact_status = (await session.execute(
                select(ApplicationArtifact.status).where(
                    ApplicationArtifact.id == uuid.UUID(ctx["artifact_id"])
                )
            )).scalar_one()

        assert (artifacts_after, generations_after, apps_after) == (
            artifacts_before,
            generations_before,
            apps_before,
        )
        assert artifact_status == "GENERATED"
        assert target.read_bytes() == before_bytes