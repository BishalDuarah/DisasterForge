"""
Sprint 6.3 — Application & Generation Read API tests.

Covers the four read-only, project-scoped GET endpoints, plus surface
registration of the Sprint 6.5 read-only artifact inspection route:

  A.  Registration + OpenAPI shape + schema safety (no workspace_root).
  B.  Authentication: every read endpoint requires a bearer token (401).
  C.  Authorization: non-members are rejected (403); all five project roles
      may read.
  D.  Application reads: list / detail / 404 on missing or cross-project.
  E.  Generation reads: list / detail / 404 on missing, wrong-app, cross-project.
  F.  Project isolation: cross-project ids never resolve; other projects'
      rows never appear in lists or child metadata.
  G.  DTO safety: no workspace_root, no physical paths, no artifact content,
      no raw specification / input snapshot, no evaluation key.
  H.  Artifact metadata: only logical paths + size + sha256 are exposed.
  I.  Deterministic ordering for both list endpoints.
  J.  Read-only semantics: GETs never mutate state nor recompute evaluation.
  K.  Alembic head remains ``7a3e5b91c2d4`` (no migration for Sprint 6.3).

No real LLM calls and no filesystem access are used or expected.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import settings
from app.db.session import async_session_maker
from app.main import app
from app.models.application import Application, ApplicationArtifact, ApplicationModule
from app.models.application_generation import ApplicationGeneration
from app.models.organization import Organization
from app.models.plan import ProjectPlan
from app.models.project import Project, ProjectMembership
from app.repositories.application import ApplicationRepository
from app.repositories.application_generation import ApplicationGenerationRepository
from app.schemas.application_generation import ApplicationGenerationDetailResponse
from app.services.auth import decode_access_token

from tests.test_sprint5_6b_generation_context import _seed_full_project
from tests.test_sprint5_6f_full_orchestration import _db_aligned_specification
from tests.test_sprint6_2_generation_api_endpoint import (
    READ_APPLICATION_DETAIL,
    READ_APPLICATION_LIST,
    READ_ARTIFACT_CONTENT,
    READ_GENERATION_DETAIL,
    READ_GENERATION_LIST,
    _build_full_project,
    _new_email,
    create_user,
    get_headers,
    login_user,
)

settings.LLM_PROVIDER = "mock"


# ---------------------------------------------------------------------------
# URL builders
# ---------------------------------------------------------------------------

def _url_list(project_id: uuid.UUID) -> str:
    return f"/api/v1/projects/{project_id}/applications"


def _url_detail(project_id: uuid.UUID, application_id: uuid.UUID) -> str:
    return f"/api/v1/projects/{project_id}/applications/{application_id}"


def _url_gen_list(project_id: uuid.UUID, application_id: uuid.UUID) -> str:
    return f"/api/v1/projects/{project_id}/applications/{application_id}/generations"


def _url_gen_detail(
    project_id: uuid.UUID,
    application_id: uuid.UUID,
    generation_id: uuid.UUID,
) -> str:
    return (
        f"/api/v1/projects/{project_id}/applications/{application_id}"
        f"/generations/{generation_id}"
    )


def _url_artifact_content(
    project_id: uuid.UUID,
    application_id: uuid.UUID,
    generation_id: uuid.UUID,
    artifact_id: uuid.UUID,
) -> str:
    return (
        f"/api/v1/projects/{project_id}/applications/{application_id}"
        f"/generations/{generation_id}/artifacts/{artifact_id}/content"
    )


# ---------------------------------------------------------------------------
# Auth + seeding helpers
# ---------------------------------------------------------------------------

def _login_ctx(client: TestClient, suffix: str = "") -> dict:
    email = _new_email() if not suffix else f"spr63-{suffix}-{uuid.uuid4().hex[:6]}@test.com"
    create_user(client, "ReadApiUser", email)
    token_resp = login_user(client, email)
    user_id = uuid.UUID(decode_access_token(token_resp["access_token"])["sub"])
    return {"headers": get_headers(token_resp), "user_id": user_id}


async def _seed_app_gen(
    session,
    *,
    seed,
    user_id: uuid.UUID,
    specification=None,
    generation_status: str = "GENERATED",
) -> dict:
    """Persist an Application + Generation + module + one artifact."""
    app_repo = ApplicationRepository()
    gen_repo = ApplicationGenerationRepository()

    application = await app_repo.create(
        session,
        project_id=seed.project.id,
        source_plan_id=seed.plan.id,
        name="Read API Application",
        description="Deterministic read fixture application.",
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
    updated = await gen_repo.update(
        session,
        generation,
        status=generation_status,
        specification=specification,
        completed_at=(
            datetime.now(timezone.utc) if generation_status != "RUNNING" else None
        ),
    )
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
        generation_id=updated.id,
        module_id=module.id,
        artifact_path="core/main.py",
        artifact_type="SOURCE",
        status="GENERATED",
        size=1234,
        sha256="a" * 64,
    )
    await session.commit()
    return {
        "application_id": str(application.id),
        "generation_id": str(updated.id),
        "module_id": str(module.id),
    }


def _spec_json(seed) -> dict | None:
    return _db_aligned_specification(seed.plan, seed.template, seed.profile).model_dump(
        mode="json"
    )


async def _seed_empty_project(
    client: TestClient, *, role: str = "OWNER"
) -> dict:
    """Seed an org + project + membership with no applications (anyio-safe)."""
    ctx = _login_ctx(client)
    org_id = uuid.uuid4()
    project_id = uuid.uuid4()
    async with async_session_maker() as session:
        session.add(Organization(id=org_id, name=f"Org-{org_id.hex[:6]}"))
        session.add(
            Project(
                id=project_id,
                name=f"Project-{project_id.hex[:6]}",
                description="Empty read project",
                disaster_type="flood",
                organization_id=org_id,
            )
        )
        session.add(
            ProjectMembership(project_id=project_id, user_id=ctx["user_id"], role=role)
        )
        await session.commit()
    ctx["project_id"] = str(project_id)
    return ctx


async def _seed_simple(
    client: TestClient, *, role: str = "OWNER", spec: bool = True
) -> dict:
    """Seed one full project + app/gen/module/artifact for the API user."""
    ctx = _login_ctx(client)
    async with async_session_maker() as session:
        seed = await _build_full_project(session, user_id=ctx["user_id"], role=role)
        data = await _seed_app_gen(
            session,
            seed=seed,
            user_id=ctx["user_id"],
            specification=_spec_json(seed) if spec else None,
        )
    ctx.update(data)
    ctx["seed"] = seed
    ctx["project_id"] = str(seed.project.id)
    return ctx


async def _seed_twin_generations(client: TestClient) -> dict:
    """One application with two GENERATED generations (ordering fixture)."""
    ctx = _login_ctx(client)
    async with async_session_maker() as session:
        seed = await _build_full_project(session, user_id=ctx["user_id"])
        first = await _seed_app_gen(
            session,
            seed=seed,
            user_id=ctx["user_id"],
            specification=_spec_json(seed),
        )
        gen_repo = ApplicationGenerationRepository()
        second = await gen_repo.create(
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
            created_by=ctx["user_id"],
        )
        updated2 = await gen_repo.update(
            session,
            second,
            status="GENERATED",
            completed_at=datetime.now(timezone.utc),
        )
        await session.commit()
    ctx.update(first)
    ctx["seed"] = seed
    ctx["project_id"] = str(seed.project.id)
    ctx["generation_id_2"] = str(updated2.id)
    return ctx


async def _seed_dual_application(client: TestClient) -> dict:
    """Two applications (different source plans) in one project."""
    ctx = _login_ctx(client)
    async with async_session_maker() as session:
        seed = await _build_full_project(session, user_id=ctx["user_id"])
        d1 = await _seed_app_gen(
            session,
            seed=seed,
            user_id=ctx["user_id"],
            specification=_spec_json(seed),
        )
        plan2 = ProjectPlan(
            id=uuid.uuid4(),
            project_id=seed.project.id,
            version=2,
            title="Second Plan",
            description="Second plan in the same project.",
            status="APPROVED",
            source="AI_GENERATED",
            source_architecture_id=seed.architecture.id,
            source_architecture_version=seed.architecture.version,
            created_by=ctx["user_id"],
        )
        session.add(plan2)
        await session.flush()

        app_repo = ApplicationRepository()
        gen_repo = ApplicationGenerationRepository()
        app2 = await app_repo.create(
            session,
            project_id=seed.project.id,
            source_plan_id=plan2.id,
            name="Second Read Application",
            created_by=ctx["user_id"],
        )
        gen2 = await gen_repo.create(
            session,
            project_id=seed.project.id,
            source_plan_id=plan2.id,
            source_plan_version=plan2.version,
            template_id=seed.template.id,
            technology_profile_id=seed.profile.id,
            agent_type="GenerationSpecificationAgent",
            agent_version="generation-specification-v1",
            prompt_version="1.0",
            provider="ModelBackedMockProvider",
            model="deterministic-test-model",
            user_request="",
            input_snapshot={"user_request": ""},
            created_by=ctx["user_id"],
        )
        gen2 = await gen_repo.update(
            session,
            gen2,
            status="GENERATED",
            completed_at=datetime.now(timezone.utc),
        )
        mod2 = await app_repo.create_module(
            session,
            application_id=app2.id,
            module_code="api",
            name="API Layer",
            module_type="BACKEND",
        )
        await app_repo.create_artifact(
            session,
            application_id=app2.id,
            generation_id=gen2.id,
            module_id=mod2.id,
            artifact_path="api/app.py",
            artifact_type="SOURCE",
            status="GENERATED",
            size=42,
            sha256="b" * 64,
        )
        await session.commit()

    ctx["seed"] = seed
    ctx["project_id"] = str(seed.project.id)
    ctx["app1"] = d1["application_id"]
    ctx["gen1"] = d1["generation_id"]
    ctx["app2"] = str(app2.id)
    ctx["gen2"] = str(gen2.id)
    return ctx


async def _seed_cross_project(client: TestClient) -> dict:
    """Project A (member) with rows + project B (no membership) with rows."""
    ctx = _login_ctx(client)
    async with async_session_maker() as session:
        seed_a = await _build_full_project(session, user_id=ctx["user_id"])
        da = await _seed_app_gen(
            session,
            seed=seed_a,
            user_id=ctx["user_id"],
            specification=_spec_json(seed_a),
        )
    async with async_session_maker() as session:
        seed_b = await _seed_full_project(session, suffix="b63")
        db_rows = await _seed_app_gen(
            session,
            seed=seed_b,
            user_id=ctx["user_id"],
            specification=None,
        )
    ctx["project_id_a"] = str(seed_a.project.id)
    ctx["app_a"] = da["application_id"]
    ctx["gen_a"] = da["generation_id"]
    ctx["project_id_b"] = str(seed_b.project.id)
    ctx["app_b"] = db_rows["application_id"]
    ctx["gen_b"] = db_rows["generation_id"]
    return ctx


# =====================================================================
# A. Registration + OpenAPI shape + schema safety
# =====================================================================


class TestOpenApiReadSurface:
    def test_read_routes_registered_read_only(self):
        paths = app.openapi()["paths"]
        for path in (
            READ_APPLICATION_LIST,
            READ_APPLICATION_DETAIL,
            READ_GENERATION_LIST,
            READ_GENERATION_DETAIL,
            READ_ARTIFACT_CONTENT,
        ):
            assert path in paths
            assert set(paths[path].keys()) == {"get"}

    def test_workspace_root_not_in_schemas(self):
        payload = json.dumps(app.openapi())
        assert "workspace_root" not in payload
        assert "artifact content" not in payload

    def test_generation_detail_schema_has_no_evaluation_and_no_spec_raw(self):
        schema = ApplicationGenerationDetailResponse.model_json_schema()
        fields = set(schema["properties"].keys())
        assert fields == {
            "application",
            "generation",
            "specification_summary",
            "modules",
            "artifacts",
        }


# =====================================================================
# B. Authentication (401)
# =====================================================================


class TestAuthentication:
    @pytest.mark.parametrize(
        "builder",
        [
            lambda pid: _url_list(pid),
            lambda pid: _url_detail(pid, uuid.uuid4()),
            lambda pid: _url_gen_list(pid, uuid.uuid4()),
            lambda pid: _url_gen_detail(pid, uuid.uuid4(), uuid.uuid4()),
            lambda pid: _url_artifact_content(
                pid, uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
            ),
        ],
    )
    def test_unauthenticated_read_is_401(self, client: TestClient, builder):
        url = builder(uuid.uuid4())
        assert client.get(url).status_code == status.HTTP_401_UNAUTHORIZED


# =====================================================================
# C. Authorization (403 / roles)
# =====================================================================


class TestAuthorization:
    @pytest.mark.parametrize(
        "builder",
        [
            lambda ctx: _url_list(uuid.UUID(ctx["project_id"])),
            lambda ctx: _url_detail(
                uuid.UUID(ctx["project_id"]), uuid.UUID(ctx["application_id"])
            ),
            lambda ctx: _url_gen_list(
                uuid.UUID(ctx["project_id"]), uuid.UUID(ctx["application_id"])
            ),
            lambda ctx: _url_gen_detail(
                uuid.UUID(ctx["project_id"]),
                uuid.UUID(ctx["application_id"]),
                uuid.UUID(ctx["generation_id"]),
            ),
            lambda ctx: _url_artifact_content(
                uuid.UUID(ctx["project_id"]),
                uuid.UUID(ctx["application_id"]),
                uuid.UUID(ctx["generation_id"]),
                uuid.uuid4(),
            ),
        ],
    )
    @pytest.mark.anyio
    async def test_non_member_rejected_for_every_read(
        self, client: TestClient, builder
    ):
        owner = await _seed_simple(client, role="OWNER")
        outsider = _login_ctx(client, suffix="who")
        url = builder(owner)
        assert client.get(url, headers=outsider["headers"]).status_code == (
            status.HTTP_403_FORBIDDEN
        )

    @pytest.mark.parametrize(
        "role", ["OWNER", "MANAGER", "DEVELOPER", "RESEARCHER", "REVIEWER"]
    )
    @pytest.mark.anyio
    async def test_all_project_roles_may_read(self, client: TestClient, role: str):
        ctx = await _seed_simple(client, role=role)
        resp_list = client.get(
            _url_list(uuid.UUID(ctx["project_id"])), headers=ctx["headers"]
        )
        assert resp_list.status_code == status.HTTP_200_OK
        resp_detail = client.get(
            _url_gen_detail(
                uuid.UUID(ctx["project_id"]),
                uuid.UUID(ctx["application_id"]),
                uuid.UUID(ctx["generation_id"]),
            ),
            headers=ctx["headers"],
        )
        assert resp_detail.status_code == status.HTTP_200_OK


# =====================================================================
# D. Application reads
# =====================================================================


class TestApplicationReads:
    @pytest.mark.anyio
    async def test_list_empty_project_returns_empty_list(self, client: TestClient):
        owner = await _seed_empty_project(client, role="OWNER")
        resp = client.get(
            _url_list(uuid.UUID(owner["project_id"])),
            headers=owner["headers"],
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.json() == []

    @pytest.mark.anyio
    async def test_list_returns_project_applications(self, client: TestClient):
        ctx = await _seed_simple(client)
        resp = client.get(
            _url_list(uuid.UUID(ctx["project_id"])), headers=ctx["headers"]
        )
        assert resp.status_code == status.HTTP_200_OK
        payload = resp.json()
        assert [a["id"] for a in payload] == [ctx["application_id"]]

    @pytest.mark.anyio
    async def test_application_detail_fields(self, client: TestClient):
        ctx = await _seed_simple(client)
        resp = client.get(
            _url_detail(
                uuid.UUID(ctx["project_id"]), uuid.UUID(ctx["application_id"])
            ),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_200_OK
        body = resp.json()
        assert body["id"] == ctx["application_id"]
        assert body["project_id"] == ctx["project_id"]
        assert body["name"] == "Read API Application"
        assert body["status"] == "DRAFT"
        assert body["source_plan_id"] is not None
        assert body["created_by"] == str(ctx["user_id"])
        assert "created_at" in body and "updated_at" in body

    @pytest.mark.anyio
    async def test_nonexistent_application_is_404(self, client: TestClient):
        ctx = await _seed_simple(client)
        resp = client.get(
            _url_detail(uuid.UUID(ctx["project_id"]), uuid.uuid4()),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.anyio
    async def test_cross_project_application_is_404(self, client: TestClient):
        ctx = await _seed_cross_project(client)
        resp = client.get(
            _url_detail(uuid.UUID(ctx["project_id_a"]), uuid.UUID(ctx["app_b"])),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND


# =====================================================================
# E. Generation reads
# =====================================================================


class TestGenerationReads:
    @pytest.mark.anyio
    async def test_generation_list_summary_fields(self, client: TestClient):
        ctx = await _seed_simple(client)
        resp = client.get(
            _url_gen_list(
                uuid.UUID(ctx["project_id"]), uuid.UUID(ctx["application_id"])
            ),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_200_OK
        payload = resp.json()
        assert len(payload) == 1
        gen = payload[0]
        assert gen["id"] == ctx["generation_id"]
        assert gen["project_id"] == ctx["project_id"]
        assert gen["status"] == "GENERATED"
        assert gen["provider"] == "ModelBackedMockProvider"
        assert gen["model"] == "deterministic-test-model"
        assert gen["agent_version"] == "generation-specification-v1"
        assert "user_request" not in gen
        assert "error_message" not in gen

    @pytest.mark.anyio
    async def test_generation_list_unknown_application_is_404(self, client: TestClient):
        ctx = await _seed_simple(client)
        resp = client.get(
            _url_gen_list(uuid.UUID(ctx["project_id"]), uuid.uuid4()),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.anyio
    async def test_generation_detail_includes_children(self, client: TestClient):
        ctx = await _seed_simple(client)
        resp = client.get(
            _url_gen_detail(
                uuid.UUID(ctx["project_id"]),
                uuid.UUID(ctx["application_id"]),
                uuid.UUID(ctx["generation_id"]),
            ),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_200_OK
        body = resp.json()
        assert body["generation"]["id"] == ctx["generation_id"]
        assert body["generation"]["status"] == "GENERATED"
        assert body["application"]["id"] == ctx["application_id"]
        assert body["specification_summary"]["module_count"] == 2
        assert body["specification_summary"]["artifact_count"] == 6
        assert [m["module_code"] for m in body["modules"]] == ["core"]
        assert len(body["artifacts"]) == 1
        assert body["artifacts"][0]["artifact_path"] == "core/main.py"

    @pytest.mark.anyio
    async def test_generation_detail_without_persisted_spec_has_null_summary(
        self, client: TestClient
    ):
        ctx = await _seed_simple(client, spec=False)
        resp = client.get(
            _url_gen_detail(
                uuid.UUID(ctx["project_id"]),
                uuid.UUID(ctx["application_id"]),
                uuid.UUID(ctx["generation_id"]),
            ),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.json()["specification_summary"] is None

    @pytest.mark.anyio
    async def test_run_record_readable(self, client: TestClient):
        # override the seeded generation to RUNNING to prove running records list too
        ctx = await _seed_simple(client, spec=False)
        async with async_session_maker() as session:
            gen = (
                await session.execute(
                    select(ApplicationGeneration).where(
                        ApplicationGeneration.id
                        == uuid.UUID(ctx["generation_id"])
                    )
                )
            ).scalar_one()
            gen.status = "RUNNING"
            await session.commit()
        resp = client.get(
            _url_gen_list(
                uuid.UUID(ctx["project_id"]), uuid.UUID(ctx["application_id"])
            ),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.json()[0]["status"] == "RUNNING"

    @pytest.mark.anyio
    async def test_nonexistent_generation_is_404(self, client: TestClient):
        ctx = await _seed_simple(client)
        resp = client.get(
            _url_gen_detail(
                uuid.UUID(ctx["project_id"]),
                uuid.UUID(ctx["application_id"]),
                uuid.uuid4(),
            ),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.anyio
    async def test_generation_of_another_application_is_404(self, client: TestClient):
        ctx = await _seed_dual_application(client)
        pid = uuid.UUID(ctx["project_id"])
        resp = client.get(
            _url_gen_detail(pid, uuid.UUID(ctx["app1"]), uuid.UUID(ctx["gen2"])),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND
        # and the reverse cross-check
        resp2 = client.get(
            _url_gen_detail(pid, uuid.UUID(ctx["app2"]), uuid.UUID(ctx["gen1"])),
            headers=ctx["headers"],
        )
        assert resp2.status_code == status.HTTP_404_NOT_FOUND


# =====================================================================
# F. Project isolation
# =====================================================================


class TestProjectIsolation:
    @pytest.mark.anyio
    async def test_applications_list_never_includes_other_projects(
        self, client: TestClient
    ):
        ctx = await _seed_cross_project(client)
        resp = client.get(
            _url_list(uuid.UUID(ctx["project_id_a"])), headers=ctx["headers"]
        )
        assert resp.status_code == status.HTTP_200_OK
        ids = [a["id"] for a in resp.json()]
        assert ctx["app_a"] in ids
        assert ctx["app_b"] not in ids

    @pytest.mark.anyio
    async def test_generation_list_never_includes_other_projects(
        self, client: TestClient
    ):
        ctx = await _seed_cross_project(client)
        resp = client.get(
            _url_gen_list(
                uuid.UUID(ctx["project_id_a"]), uuid.UUID(ctx["app_a"])
            ),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_200_OK
        ids = [g["id"] for g in resp.json()]
        assert ctx["gen_a"] in ids
        assert ctx["gen_b"] not in ids

    @pytest.mark.anyio
    async def test_cross_project_generation_is_404(self, client: TestClient):
        ctx = await _seed_cross_project(client)
        resp = client.get(
            _url_gen_detail(
                uuid.UUID(ctx["project_id_a"]),
                uuid.UUID(ctx["app_a"]),
                uuid.UUID(ctx["gen_b"]),
            ),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.anyio
    async def test_generation_detail_scopes_artifacts_to_project(
        self, client: TestClient
    ):
        ctx = await _seed_cross_project(client)
        resp = client.get(
            _url_gen_detail(
                uuid.UUID(ctx["project_id_a"]),
                uuid.UUID(ctx["app_a"]),
                uuid.UUID(ctx["gen_a"]),
            ),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_200_OK
        body = resp.json()
        assert all(
            a["application_id"] == ctx["app_a"] for a in body["artifacts"]
        )
        assert all(a["generation_id"] == ctx["gen_a"] for a in body["artifacts"])


# =====================================================================
# G. DTO safety
# =====================================================================


class TestDtoSafety:
    def _assert_no_leakage(self, text: str):
        lowered = text.lower()
        assert "workspace_root" not in lowered
        assert "workspace" not in lowered
        assert ":\\" not in text  # windows drive / absolute path
        assert "c:/" not in text.lower()

    @pytest.mark.anyio
    async def test_read_responses_have_no_workspace_or_path_leakage(
        self, client: TestClient
    ):
        ctx = await _seed_simple(client)
        pid = uuid.UUID(ctx["project_id"])
        aid = uuid.UUID(ctx["application_id"])
        gid = uuid.UUID(ctx["generation_id"])
        for url in (
            _url_list(pid),
            _url_detail(pid, aid),
            _url_gen_list(pid, aid),
            _url_gen_detail(pid, aid, gid),
        ):
            resp = client.get(url, headers=ctx["headers"])
            assert resp.status_code == status.HTTP_200_OK
            self._assert_no_leakage(resp.text)

    @pytest.mark.anyio
    async def test_generation_detail_exposes_no_artifact_content_or_raw_spec(
        self, client: TestClient
    ):
        ctx = await _seed_simple(client)
        resp = client.get(
            _url_gen_detail(
                uuid.UUID(ctx["project_id"]),
                uuid.UUID(ctx["application_id"]),
                uuid.UUID(ctx["generation_id"]),
            ),
            headers=ctx["headers"],
        )
        body = resp.json()
        for artifact in body["artifacts"]:
            assert "content" not in artifact
            assert "contents" not in artifact
        assert "input_snapshot" not in body["generation"]
        assert "specification" not in body["generation"]
        assert "specification" not in body


# =====================================================================
# H. Artifact metadata
# =====================================================================


class TestArtifactMetadata:
    @pytest.mark.anyio
    async def test_artifact_metadata_is_logical_only(self, client: TestClient):
        ctx = await _seed_simple(client)
        resp = client.get(
            _url_gen_detail(
                uuid.UUID(ctx["project_id"]),
                uuid.UUID(ctx["application_id"]),
                uuid.UUID(ctx["generation_id"]),
            ),
            headers=ctx["headers"],
        )
        body = resp.json()
        artifact = body["artifacts"][0]
        assert artifact["artifact_path"] == "core/main.py"
        assert artifact["size"] == 1234
        assert artifact["sha256"] == "a" * 64
        assert artifact["status"] == "GENERATED"
        assert artifact["artifact_type"] == "SOURCE"
        assert "content" not in artifact


# =====================================================================
# I. Deterministic ordering
# =====================================================================


class TestDeterministicOrdering:
    @pytest.mark.anyio
    async def test_applications_list_newest_first_stable(self, client: TestClient):
        ctx = await _seed_dual_application(client)
        pid = uuid.UUID(ctx["project_id"])
        async with async_session_maker() as session:
            rows = (
                await session.execute(
                    select(Application).where(Application.project_id == pid)
                )
            ).scalars().all()
            expected = [
                str(r.id)
                for r in sorted(
                    rows, key=lambda r: (r.created_at, r.id), reverse=True
                )
            ]
        resp = client.get(_url_list(pid), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_200_OK
        assert [a["id"] for a in resp.json()] == expected
        assert set(expected) == {ctx["app1"], ctx["app2"]}

    @pytest.mark.anyio
    async def test_generations_list_newest_first_stable(self, client: TestClient):
        ctx = await _seed_twin_generations(client)
        pid = uuid.UUID(ctx["project_id"])
        aid = uuid.UUID(ctx["application_id"])
        async with async_session_maker() as session:
            rows = (
                await session.execute(
                    select(ApplicationGeneration)
                    .where(
                        ApplicationGeneration.project_id == pid,
                        ApplicationGeneration.source_plan_id
                        == ctx["seed"].plan.id,
                    )
                )
            ).scalars().all()
            expected = [
                str(r.id)
                for r in sorted(
                    rows, key=lambda r: (r.created_at, r.id), reverse=True
                )
            ]
            assert len(expected) == 2
        resp = client.get(_url_gen_list(pid, aid), headers=ctx["headers"])
        assert resp.status_code == status.HTTP_200_OK
        assert [g["id"] for g in resp.json()] == expected


# =====================================================================
# J. Read-only semantics (no mutation, no evaluation recomputation)
# =====================================================================


class TestReadOnlySemantics:
    @pytest.mark.anyio
    async def test_generation_detail_never_returns_evaluation(self, client: TestClient):
        ctx = await _seed_simple(client)
        resp = client.get(
            _url_gen_detail(
                uuid.UUID(ctx["project_id"]),
                uuid.UUID(ctx["application_id"]),
                uuid.UUID(ctx["generation_id"]),
            ),
            headers=ctx["headers"],
        )
        assert resp.status_code == status.HTTP_200_OK
        assert "evaluation" not in resp.json()

    @pytest.mark.anyio
    async def test_reads_do_not_mutate_generation_state(self, client: TestClient):
        ctx = await _seed_simple(client)
        pid = uuid.UUID(ctx["project_id"])
        aid = uuid.UUID(ctx["application_id"])
        gid = uuid.UUID(ctx["generation_id"])

        for url in (
            _url_list(pid),
            _url_detail(pid, aid),
            _url_gen_list(pid, aid),
            _url_gen_detail(pid, aid, gid),
        ):
            resp = client.get(url, headers=ctx["headers"])
            assert resp.status_code == status.HTTP_200_OK

        async with async_session_maker() as session:
            generation = (
                await session.execute(
                    select(ApplicationGeneration).where(
                        ApplicationGeneration.id == gid
                    )
                )
            ).scalar_one()
            count_apps = (
                await session.execute(
                    select(Application).where(Application.project_id == pid)
                )
            ).scalar_one()
            count_gens = (
                await session.execute(
                    select(ApplicationGeneration).where(
                        ApplicationGeneration.id == gid
                    )
                )
            ).scalar_one()
            count_artifacts = (
                await session.execute(
                    select(ApplicationArtifact).where(
                        ApplicationArtifact.generation_id == gid
                    )
                )
            ).scalars().all()
            assert count_apps.status == "DRAFT"
            assert count_gens.status == "GENERATED"
            assert len(list(count_artifacts)) == 1
            assert generation.status == "GENERATED"


# =====================================================================
# K. Alembic head integrity (no migration for Sprint 6.3)
# =====================================================================


class TestAlembicHeadIntegrity:
    def test_no_new_alembic_head(self):
        from pathlib import Path

        versions_dir = (
            Path(__file__).resolve().parent.parent / "alembic" / "versions"
        )
        revisions = {}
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