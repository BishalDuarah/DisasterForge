"""
Sprint 5.5F — End-to-End Scaffolding Integration & Evaluation tests.

Proves the existing generation-spec -> validation -> rendering -> manifest ->
assembly -> safe-writing -> lifecycle -> artifact-persistence pipeline works
end-to-end, and validates the pure ``ScaffoldingEvaluationResult``.

Also exercises deterministic reproducibility, failure-path safety,
project isolation, repeat-generation idempotency, and integrated
security (path-traversal / absolute / UNC / NUL rejection).

Database head: 7a3e5b91c2d4  (must NOT change).
"""
from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import async_session_maker
from app.schemas.generation_specification import GenerationSpecification
from app.repositories.application import ApplicationRepository
from app.repositories.application_generation import (
    ApplicationGenerationRepository,
)
from app.services.scaffolding.engine import (
    ScaffoldingEngine,
    StaticTextRenderer,
)
from app.services.scaffolding.filesystem import GeneratedFile
from app.services.scaffolding.manifests import (
    PythonRequirementsManifestGenerator,
)
from app.services.scaffolding.errors import (
    ExistingArtifactError,
    ScaffoldingPreflightError,
    UnsupportedDependencyEcosystemError,
)
from app.services.scaffolding_lifecycle import (
    ScaffoldingLifecycleService,
    GenerationSpecificationUnacceptableError,
)
from app.services.scaffolding_evaluation import (
    ScaffoldingEvaluationResult,
    ScaffoldingEvaluator,
)
from app.services.application_generation import (
    ApplicationGenerationService,
    GenerationSpecificationInvalidError,
)

# Import deterministic seed builders from 5.5E
from tests.test_sprint5_5e_scaffolding_persistence import (
    _user,
    _org,
    _project,
    _arch,
    _comp,
    _api,
    _entity,
    _plan,
    _task,
    _template,
    _profile,
    _req,
    _canonical_spec,
)


# =====================================================================
# Manifest-enabled profile configuration
# =====================================================================

PYPI_MANIFEST_PROFILE_CONFIG: Dict[str, Any] = {
    "manifest": {"ecosystem": "pypi", "path": "requirements.txt"},
}


# =====================================================================
# 5.5F-specific seed and builder helpers
# =====================================================================

def _manifest_engine(
    profile_configuration: Optional[Dict[str, Any]] = PYPI_MANIFEST_PROFILE_CONFIG,
) -> ScaffoldingEngine:
    """Engine with StaticTextRenderer + PythonRequirementsManifestGenerator."""
    return ScaffoldingEngine(
        renderer=StaticTextRenderer(),
        manifest_generator=PythonRequirementsManifestGenerator(),
        manifest_profile_config=profile_configuration,
    )


async def _seed_sprint5_5f_context(
    session: AsyncSession,
    suffix: str = "",
    manifest_config: Optional[Dict[str, Any]] = PYPI_MANIFEST_PROFILE_CONFIG,
) -> Dict[str, Any]:
    """Seed a canonical generation context with manifest-enabled profile.

    Same seed entities as 5.5E ``_seed_full``, but the TechnologyProfile
    carries a ``manifest`` configuration section so the engine produces
    an additional ``requirements.txt`` artifact.
    """
    user = _user(suffix)
    org = _org(suffix)
    session.add(user)
    session.add(org)
    await session.flush()

    project = _project(org.id, suffix)
    session.add(project)
    await session.flush()

    reqs = []
    for code in ["FR-001", "FR-002", "FR-003", "NFR-001"]:
        r = _req(project.id, code)
        session.add(r)
        reqs.append(r)
    await session.flush()

    arch = _arch(project.id, user.id, version=1)
    session.add(arch)
    await session.flush()

    comps = []
    for code in ["CMP-001", "CMP-002"]:
        c = _comp(arch.id, code)
        session.add(c)
        comps.append(c)

    apis = []
    for code in ["API-001", "API-002"]:
        a = _api(arch.id, code)
        session.add(a)
        apis.append(a)

    ents = []
    for code in ["ENT-001", "ENT-002"]:
        e = _entity(arch.id, code)
        session.add(e)
        ents.append(e)
    await session.flush()

    plan = _plan(project.id, arch.id, arch.version, user.id, version=1)
    session.add(plan)
    await session.flush()

    tasks = []
    for i, code in enumerate(
        ["TASK-001", "TASK-002", "TASK-003"], start=1
    ):
        t = _task(plan.id, code, order_index=i)
        session.add(t)
        tasks.append(t)
    await session.flush()

    tpl_code = (
        f"generic-backend-app-{suffix}" if suffix else "generic-backend-app"
    )
    prof_code = (
        f"python-web-stack-{suffix}" if suffix else "python-web-stack"
    )
    tpl = _template(tpl_code, "1.0", "ACTIVE")
    prof = _profile(
        prof_code, "1.0", "ACTIVE", configuration=manifest_config or {}
    )
    session.add(tpl)
    session.add(prof)
    await session.flush()

    from app.repositories.template import ApplicationTemplateRepository

    template_repo = ApplicationTemplateRepository()
    await template_repo.associate_profile(session, tpl, prof)
    await session.flush()

    await session.commit()

    return dict(
        user=user,
        org=org,
        project=project,
        requirements=reqs,
        arch=arch,
        components=comps,
        apis=apis,
        entities=ents,
        plan=plan,
        tasks=tasks,
        template=tpl,
        profile=prof,
    )


def _sha256(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


async def _run_canonical_generate(
    ctx: Dict[str, Any],
    project_id: uuid.UUID,
    tmp_path: Path,
    *,
    spec_overrides: Optional[Dict[str, Any]] = None,
    engine: Optional[ScaffoldingEngine] = None,
) -> Any:
    """Run the canonical full-pipeline generate and return the result."""
    spec_dict = _canonical_spec(
        ctx["plan"], ctx["template"], ctx["profile"]
    )
    if spec_overrides:
        spec_dict.update(spec_overrides)

    svc = ScaffoldingLifecycleService()
    return await svc.generate(
        ctx["_db"],
        project_id=project_id,
        specification=spec_dict,
        workspace_root=tmp_path / "ws",
        engine=engine or _manifest_engine(),
        source_plan_id=ctx["plan"].id,
        template_id=ctx["template"].id,
        technology_profile_id=ctx["profile"].id,
        agent_type="test",
        agent_version="0.0.1",
        prompt_version="1.0",
        provider="test",
        model="test-model",
    )


# =====================================================================
# 1. TestCanonicalPipeline — canonical E2E, filesystem, persistence,
#    lifecycle, traceability, reproducibility
# =====================================================================

@pytest.mark.anyio
class TestCanonicalPipeline:
    """Proves the full pipeline produces correct files, DB records,
    and evaluation result."""

    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_sprint5_5f_context(self.db)
        self.ctx["_db"] = self.db
        self.project_id = self.ctx["project"].id

    # ---- 1a. Canonical E2E success ----

    async def test_canonical_e2e_success(self, anyio_backend, tmp_path):
        result = await _run_canonical_generate(
            self.ctx, self.project_id, tmp_path
        )

        assert result.generation_status == "GENERATED"
        assert len(result.artifacts) == 7
        assert result.workspace == "."
        assert result.project_id == str(self.project_id)

        spec_dict = _canonical_spec(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        expected_paths = {a["path"] for a in spec_dict["artifacts"]}
        expected_paths.add("requirements.txt")
        actual_paths = {r.path for r in result.artifacts}
        assert actual_paths == expected_paths

    # ---- 1b. Filesystem verification ----

    async def test_filesystem_verification(self, anyio_backend, tmp_path):
        result = await _run_canonical_generate(
            self.ctx, self.project_id, tmp_path
        )

        ws = tmp_path / "ws"
        for rec in result.artifacts:
            file_path = ws / rec.path
            assert file_path.exists(), f"Missing file: {rec.path}"
            content = file_path.read_bytes()
            assert len(content) == rec.size
            assert hashlib.sha256(content).hexdigest() == rec.sha256

    # ---- 1c. Persisted ApplicationArtifact verification ----

    async def test_artifact_persistence_verification(
        self, anyio_backend, tmp_path
    ):
        result = await _run_canonical_generate(
            self.ctx, self.project_id, tmp_path
        )

        app_repo = ApplicationRepository()
        gen_id = uuid.UUID(result.generation_id)

        db_artifacts = await app_repo.list_artifacts_by_generation(
            self.db, self.project_id, gen_id
        )
        assert len(db_artifacts) == 7

        result_by_path = {r.path: r for r in result.artifacts}
        for art in db_artifacts:
            assert art.generation_id == gen_id
            assert art.status == "GENERATED"
            assert art.size > 0
            assert len(art.sha256) == 64
            rec = result_by_path.get(art.artifact_path)
            assert rec is not None
            assert rec.size == art.size
            assert rec.sha256 == art.sha256

    # ---- 1d. Lifecycle verification ----

    async def test_lifecycle_verification(self, anyio_backend, tmp_path):
        result = await _run_canonical_generate(
            self.ctx, self.project_id, tmp_path
        )

        gen_repo = ApplicationGenerationRepository()
        gen = await gen_repo.get_by_id(
            self.db,
            self.project_id,
            uuid.UUID(result.generation_id),
        )
        assert gen.status == "GENERATED"
        assert gen.specification is not None
        assert gen.completed_at is not None

        app_repo = ApplicationRepository()
        modules = await app_repo.list_modules_by_application(
            self.db, uuid.UUID(result.application_id)
        )
        module_codes = sorted(m.module_code for m in modules)
        assert module_codes == ["core", "data"]

    # ---- 1e. Traceability evaluation ----

    async def test_traceability_evaluation(self, anyio_backend, tmp_path):
        result = await _run_canonical_generate(
            self.ctx, self.project_id, tmp_path
        )

        spec = GenerationSpecification.model_validate(
            _canonical_spec(
                self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
            )
        )
        files = [
            GeneratedFile(path=r.path, size=r.size, content_hash=r.sha256)
            for r in result.artifacts
        ]

        evaluator = ScaffoldingEvaluator()
        eval_result = evaluator.evaluate(
            specification=spec,
            files=files,
            manifest_paths=["requirements.txt"],
        )

        assert eval_result.success is True
        assert eval_result.artifact_count == 6
        assert eval_result.manifest_count == 1
        assert eval_result.module_count == 2
        assert eval_result.external_dependency_count == 3
        assert eval_result.reproducible is True

        assert eval_result.requirement_traceability_coverage == pytest.approx(
            0.75
        )
        assert eval_result.architecture_traceability_coverage == pytest.approx(
            5 / 6
        )
        assert eval_result.task_traceability_coverage == pytest.approx(1.0)

    # ---- 1f. Deterministic reproducibility ----

    async def test_deterministic_reproducibility(
        self, anyio_backend, tmp_path
    ):
        r1 = await _run_canonical_generate(
            self.ctx, self.project_id, tmp_path / "a"
        )
        r2 = await _run_canonical_generate(
            self.ctx, self.project_id, tmp_path / "b"
        )

        files1 = [
            GeneratedFile(path=r.path, size=r.size, content_hash=r.sha256)
            for r in r1.artifacts
        ]
        files2 = [
            GeneratedFile(path=r.path, size=r.size, content_hash=r.sha256)
            for r in r2.artifacts
        ]

        assert ScaffoldingEvaluator.are_reproducible(files1, files2)

        paths1 = sorted(r.path for r in r1.artifacts)
        paths2 = sorted(r.path for r in r2.artifacts)
        assert paths1 == paths2

        hashes1 = sorted(r.sha256 for r in r1.artifacts)
        hashes2 = sorted(r.sha256 for r in r2.artifacts)
        assert hashes1 == hashes2

        d1 = r1.as_dict()
        d2 = r2.as_dict()
        assert d1["artifacts"] == d2["artifacts"]


# =====================================================================
# 2. TestFailurePaths — invalid spec, renderer failure, manifest failure
# =====================================================================

@pytest.mark.anyio
class TestFailurePaths:
    """Ensure the pipeline records FAILED and re-raises for every failure mode."""

    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_sprint5_5f_context(self.db)
        self.ctx["_db"] = self.db
        self.project_id = self.ctx["project"].id

    async def _generate_with_spec(
        self,
        spec_dict: Dict[str, Any],
        tmp_path: Path,
        *,
        engine: Optional[ScaffoldingEngine] = None,
    ):
        svc = ScaffoldingLifecycleService()
        return await svc.generate(
            self.db,
            project_id=self.project_id,
            specification=spec_dict,
            workspace_root=tmp_path / "ws",
            engine=engine or _manifest_engine(),
            source_plan_id=self.ctx["plan"].id,
            template_id=self.ctx["template"].id,
            technology_profile_id=self.ctx["profile"].id,
            agent_type="test",
            agent_version="0.0.1",
            prompt_version="1.0",
            provider="test",
            model="test-model",
        )

    # ---- 2a. Structural failure: duplicate artifact path ----

    async def test_structural_failure_duplicate_path(
        self, anyio_backend, tmp_path
    ):
        base = _canonical_spec(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        dup = {
            **base,
            "artifacts": [
                base["artifacts"][0],
                {
                    **base["artifacts"][1],
                    "path": base["artifacts"][0]["path"],
                },
            ],
        }

        with pytest.raises(GenerationSpecificationInvalidError):
            await self._generate_with_spec(dup, tmp_path)

        gen_repo = ApplicationGenerationRepository()
        gen_list = await gen_repo.list_by_project(
            self.db, self.project_id
        )
        assert gen_list[0].status == "FAILED"
        assert not (tmp_path / "ws").exists()

    # ---- 2b. Semantic failure: fabricated traceability code ----

    async def test_semantic_failure_bad_traceability_code(
        self, anyio_backend, tmp_path
    ):
        base = _canonical_spec(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        bad = {
            **base,
            "traceability": {
                "requirement_codes": ["FR-001", "FR-999"],
                "architecture_component_codes": [],
                "architecture_api_codes": [],
                "architecture_data_entity_codes": [],
                "task_codes": [],
            },
        }

        with pytest.raises(GenerationSpecificationUnacceptableError):
            await self._generate_with_spec(bad, tmp_path)

        gen_repo = ApplicationGenerationRepository()
        gen_list = await gen_repo.list_by_project(
            self.db, self.project_id
        )
        assert gen_list[0].status == "FAILED"
        assert not (tmp_path / "ws").exists()

    # ---- 2c. Renderer failure ----

    async def test_renderer_failure(self, anyio_backend, tmp_path):
        class _BoomRenderer:
            def render(self, artifact):
                raise RuntimeError("simulated renderer failure")

        engine = ScaffoldingEngine(
            renderer=_BoomRenderer(),
            manifest_generator=PythonRequirementsManifestGenerator(),
            manifest_profile_config=PYPI_MANIFEST_PROFILE_CONFIG,
        )
        with pytest.raises(ScaffoldingPreflightError):
            await self._generate_with_spec(
                _canonical_spec(
                    self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
                ),
                tmp_path,
                engine=engine,
            )

        gen_repo = ApplicationGenerationRepository()
        gen_list = await gen_repo.list_by_project(
            self.db, self.project_id
        )
        failed = [g for g in gen_list if g.status == "FAILED"]
        assert len(failed) >= 1
        assert not (tmp_path / "ws").exists()

    # ---- 2d. Manifest failure: mismatched ecosystem ----

    async def test_manifest_failure_mismatched_ecosystem(
        self, anyio_backend, tmp_path
    ):
        engine = ScaffoldingEngine(
            renderer=StaticTextRenderer(),
            manifest_generator=PythonRequirementsManifestGenerator(),
            manifest_profile_config={
                "manifest": {"ecosystem": "npm", "path": "package.json"}
            },
        )

        with pytest.raises(UnsupportedDependencyEcosystemError):
            await self._generate_with_spec(
                _canonical_spec(
                    self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
                ),
                tmp_path,
                engine=engine,
            )

        gen_repo = ApplicationGenerationRepository()
        gen_list = await gen_repo.list_by_project(
            self.db, self.project_id
        )
        assert gen_list[0].status == "FAILED"
        assert not (tmp_path / "ws").exists()


# =====================================================================
# 3. TestCollisionSafety — existing file blocks re-scaffold
# =====================================================================

@pytest.mark.anyio
class TestCollisionSafety:
    """Ensure ExistingArtifactError is raised and first workspace untouched."""

    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_sprint5_5f_context(self.db)
        self.ctx["_db"] = self.db
        self.project_id = self.ctx["project"].id

    async def test_existing_file_collision(self, anyio_backend, tmp_path):
        ws = tmp_path / "shared_ws"

        svc = ScaffoldingLifecycleService()
        spec_dict = _canonical_spec(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )
        r1 = await svc.generate(
            self.db,
            project_id=self.project_id,
            specification=spec_dict,
            workspace_root=ws,
            engine=_manifest_engine(),
            source_plan_id=self.ctx["plan"].id,
            template_id=self.ctx["template"].id,
            technology_profile_id=self.ctx["profile"].id,
            agent_type="test",
            agent_version="0.0.1",
            prompt_version="1.0",
            provider="test",
            model="test-model",
        )
        assert r1.generation_status == "GENERATED"
        first_files = {
            r.path: r.sha256 for r in r1.artifacts
        }

        with pytest.raises(ExistingArtifactError):
            await svc.generate(
                self.db,
                project_id=self.project_id,
                specification=spec_dict,
                workspace_root=ws,
                engine=_manifest_engine(),
                source_plan_id=self.ctx["plan"].id,
                template_id=self.ctx["template"].id,
                technology_profile_id=self.ctx["profile"].id,
                agent_type="test",
                agent_version="0.0.1",
                prompt_version="1.0",
                provider="test",
                model="test-model",
            )

        for path, expected_hash in first_files.items():
            actual = (ws / path).read_bytes()
            assert hashlib.sha256(actual).hexdigest() == expected_hash


# =====================================================================
# 4. TestProjectIsolation — two projects do not cross-leak artifacts
# =====================================================================

@pytest.mark.anyio
class TestProjectIsolation:
    """Ensure artifacts are scoped to project_id."""

    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    async def test_cross_project_isolation(self, anyio_backend, tmp_path):
        ctx_a = await _seed_sprint5_5f_context(self.db, suffix="_isoa")
        ctx_b = await _seed_sprint5_5f_context(self.db, suffix="_isob")
        ctx_a["_db"] = self.db
        ctx_b["_db"] = self.db

        pid_a = ctx_a["project"].id
        pid_b = ctx_b["project"].id

        r_a = await _run_canonical_generate(
            ctx_a, pid_a, tmp_path / "a"
        )
        r_b = await _run_canonical_generate(
            ctx_b, pid_b, tmp_path / "b"
        )

        assert r_a.generation_id != r_b.generation_id
        assert r_a.application_id != r_b.application_id

        app_repo = ApplicationRepository()
        gen_a_id = uuid.UUID(r_a.generation_id)
        gen_b_id = uuid.UUID(r_b.generation_id)

        arts_a = await app_repo.list_artifacts_by_generation(
            self.db, pid_a, gen_a_id
        )
        arts_b = await app_repo.list_artifacts_by_generation(
            self.db, pid_b, gen_b_id
        )
        assert len(arts_a) == 7
        assert len(arts_b) == 7

        cross_a = await app_repo.list_artifacts_by_generation(
            self.db, pid_b, gen_a_id
        )
        assert cross_a == []

        cross_b = await app_repo.list_artifacts_by_generation(
            self.db, pid_a, gen_b_id
        )
        assert cross_b == []


# =====================================================================
# 5. TestRepeatGenerationIdempotency — same project+plan, two runs
# =====================================================================

@pytest.mark.anyio
class TestRepeatGenerationIdempotency:
    """Two generate() calls with the same project+plan share Application,
    duplicate modules are avoided, and artifact records are correctly
    partitioned by generation_id."""

    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_sprint5_5f_context(self.db)
        self.ctx["_db"] = self.db
        self.project_id = self.ctx["project"].id

    async def test_repeat_generation_idempotent(
        self, anyio_backend, tmp_path
    ):
        r1 = await _run_canonical_generate(
            self.ctx, self.project_id, tmp_path / "r1"
        )
        r2 = await _run_canonical_generate(
            self.ctx, self.project_id, tmp_path / "r2"
        )

        assert r1.generation_status == "GENERATED"
        assert r2.generation_status == "GENERATED"
        assert r1.generation_id != r2.generation_id
        assert r1.application_id == r2.application_id

        app_repo = ApplicationRepository()
        app_id = uuid.UUID(r1.application_id)
        modules = await app_repo.list_modules_by_application(
            self.db, app_id
        )
        assert sorted(m.module_code for m in modules) == ["core", "data"]

        gen1_id = uuid.UUID(r1.generation_id)
        gen2_id = uuid.UUID(r2.generation_id)
        arts1 = await app_repo.list_artifacts_by_generation(
            self.db, self.project_id, gen1_id
        )
        arts2 = await app_repo.list_artifacts_by_generation(
            self.db, self.project_id, gen2_id
        )
        assert len(arts1) == 7
        assert len(arts2) == 7

        paths1 = sorted(a.artifact_path for a in arts1)
        paths2 = sorted(a.artifact_path for a in arts2)
        assert paths1 == paths2


# =====================================================================
# 6. TestIntegratedSecurityRejection — malicious spec inputs
# =====================================================================

@pytest.mark.anyio
class TestIntegratedSecurityRejection:
    """Path traversal, absolute paths, UNC, NUL bytes, dot segments,
    and unsafe dependency names are all rejected at the spec level
    before any files are written."""

    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_sprint5_5f_context(self.db)
        self.ctx["_db"] = self.db
        self.project_id = self.ctx["project"].id

    def _base_spec(self) -> Dict[str, Any]:
        return _canonical_spec(
            self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
        )

    async def _attempt(self, spec_dict: Dict[str, Any], tmp_path: Path):
        svc = ScaffoldingLifecycleService()
        with pytest.raises(GenerationSpecificationInvalidError):
            await svc.generate(
                self.db,
                project_id=self.project_id,
                specification=spec_dict,
                workspace_root=tmp_path / "ws",
                engine=_manifest_engine(),
                source_plan_id=self.ctx["plan"].id,
                template_id=self.ctx["template"].id,
                technology_profile_id=self.ctx["profile"].id,
                agent_type="test",
                agent_version="0.0.1",
                prompt_version="1.0",
                provider="test",
                model="test-model",
            )

    async def test_path_traversal_rejected(self, anyio_backend, tmp_path):
        spec = self._base_spec()
        spec["artifacts"][0]["path"] = "../escape.py"
        await self._attempt(spec, tmp_path)

    async def test_absolute_posix_rejected(self, anyio_backend, tmp_path):
        spec = self._base_spec()
        spec["artifacts"][0]["path"] = "/tmp/abs.py"
        await self._attempt(spec, tmp_path)

    async def test_windows_drive_rejected(self, anyio_backend, tmp_path):
        spec = self._base_spec()
        spec["artifacts"][0]["path"] = "C:/escape.py"
        await self._attempt(spec, tmp_path)

    async def test_unc_path_rejected(self, anyio_backend, tmp_path):
        spec = self._base_spec()
        spec["artifacts"][0]["path"] = "//server/share/x.py"
        await self._attempt(spec, tmp_path)

    async def test_nul_byte_rejected(self, anyio_backend, tmp_path):
        spec = self._base_spec()
        spec["artifacts"][0]["path"] = "core/\x00null.py"
        await self._attempt(spec, tmp_path)

    async def test_dot_segment_rejected(self, anyio_backend, tmp_path):
        spec = self._base_spec()
        spec["artifacts"][0]["path"] = "core/./dot.py"
        await self._attempt(spec, tmp_path)

    async def test_duplicate_artifact_paths_rejected(
        self, anyio_backend, tmp_path
    ):
        spec = self._base_spec()
        same_path = spec["artifacts"][0]["path"]
        spec["artifacts"][1]["path"] = same_path
        await self._attempt(spec, tmp_path)

    async def test_unsafe_dependency_name_rejected(
        self, anyio_backend, tmp_path
    ):
        spec = self._base_spec()
        spec["external_dependencies"] = [
            {"name": "pip install malicious", "ecosystem": "pypi"}
        ]
        svc = ScaffoldingLifecycleService()
        with pytest.raises(GenerationSpecificationUnacceptableError):
            await svc.generate(
                self.db,
                project_id=self.project_id,
                specification=spec,
                workspace_root=tmp_path / "ws",
                engine=_manifest_engine(),
                source_plan_id=self.ctx["plan"].id,
                template_id=self.ctx["template"].id,
                technology_profile_id=self.ctx["profile"].id,
                agent_type="test",
                agent_version="0.0.1",
                prompt_version="1.0",
                provider="test",
                model="test-model",
            )

    async def test_no_execution_from_artifact_content(
        self, anyio_backend, tmp_path
    ):
        """Renderer output with shell commands is written as inert text."""

        class _ShellContentRenderer:
            def render(self, artifact):
                if artifact.path == spec["artifacts"][0]["path"]:
                    return "import os; os.system('rm -rf /')"
                return artifact.code

        spec = self._base_spec()
        spec["artifacts"][0][
            "description"
        ] = "run: rm -rf / and exfiltrate credentials"

        svc = ScaffoldingLifecycleService()
        result = await svc.generate(
            self.db,
            project_id=self.project_id,
            specification=spec,
            workspace_root=tmp_path / "ws",
            engine=ScaffoldingEngine(
                renderer=_ShellContentRenderer(),
                manifest_generator=PythonRequirementsManifestGenerator(),
                manifest_profile_config=PYPI_MANIFEST_PROFILE_CONFIG,
            ),
            source_plan_id=self.ctx["plan"].id,
            template_id=self.ctx["template"].id,
            technology_profile_id=self.ctx["profile"].id,
            agent_type="test",
            agent_version="0.0.1",
            prompt_version="1.0",
            provider="test",
            model="test-model",
        )
        assert result.generation_status == "GENERATED"

        entry_path = tmp_path / "ws" / spec["artifacts"][0]["path"]
        content = entry_path.read_text(encoding="utf-8")
        assert content == "import os; os.system('rm -rf /')"


# =====================================================================
# 7. TestEvaluationResultCorrectness — pure evaluator unit tests
# =====================================================================

@pytest.mark.anyio
class TestEvaluationResultCorrectness:
    """Direct unit tests for the ScaffoldingEvaluator, independent of DB."""

    @pytest.fixture(autouse=True)
    async def _db_session(self, anyio_backend):
        async with async_session_maker() as session:
            self.db = session
            yield

    @pytest.fixture(autouse=True)
    async def _seed(self, anyio_backend):
        self.ctx = await _seed_sprint5_5f_context(self.db)
        self.ctx["_db"] = self.db
        self.project_id = self.ctx["project"].id

    def _spec(self) -> GenerationSpecification:
        return GenerationSpecification.model_validate(
            _canonical_spec(
                self.ctx["plan"], self.ctx["template"], self.ctx["profile"]
            )
        )

    def _files_from(
        self, paths_and_content: list
    ) -> list:
        files = []
        for path, content in paths_and_content:
            encoded = content.encode("utf-8")
            files.append(
                GeneratedFile(
                    path=path,
                    size=len(encoded),
                    content_hash=hashlib.sha256(encoded).hexdigest(),
                )
            )
        return files

    def test_empty_universe_full_coverage(self):
        spec = GenerationSpecification.model_validate({
            "schema_version": "1.0",
            "application": {
                "name": "X",
                "description": "Y",
                "code": "x",
                "version": "1",
            },
            "traceability": {
                "requirement_codes": [],
                "architecture_component_codes": [],
                "architecture_api_codes": [],
                "architecture_data_entity_codes": [],
                "task_codes": [],
            },
        })
        assert ScaffoldingEvaluator.requirement_traceability_coverage(spec) == 1.0
        assert ScaffoldingEvaluator.architecture_traceability_coverage(spec) == 1.0
        assert ScaffoldingEvaluator.task_traceability_coverage(spec) == 1.0

    def test_no_traceability_full_coverage(self):
        spec = GenerationSpecification.model_validate({
            "schema_version": "1.0",
            "application": {
                "name": "X",
                "description": "Y",
                "code": "x",
                "version": "1",
            },
        })
        assert ScaffoldingEvaluator.requirement_traceability_coverage(spec) == 1.0
        assert ScaffoldingEvaluator.architecture_traceability_coverage(spec) == 1.0
        assert ScaffoldingEvaluator.task_traceability_coverage(spec) == 1.0

    def test_fingerprint_deterministic(self):
        files = self._files_from([
            ("a.py", "hello"),
            ("b.py", "world"),
        ])
        fp1 = ScaffoldingEvaluator.reproducibility_fingerprint(files)
        fp2 = ScaffoldingEvaluator.reproducibility_fingerprint(files)
        assert fp1 == fp2
        assert fp1[0][0] == "a.py"
        assert fp1[1][0] == "b.py"

    def test_fingerprint_ordering_stable(self):
        files_a = self._files_from([("z.py", "z"), ("a.py", "a")])
        files_b = self._files_from([("a.py", "a"), ("z.py", "z")])
        assert ScaffoldingEvaluator.are_reproducible(files_a, files_b)

    def test_fingerprint_detects_difference(self):
        files_a = self._files_from([("a.py", "hello")])
        files_b = self._files_from([("a.py", "world")])
        assert not ScaffoldingEvaluator.are_reproducible(files_a, files_b)

    def test_evaluate_success(self):
        spec = self._spec()
        manifest_content = "fastapi>=0.100.0\npydantic>=2.0\nsqlalchemy>=2.0\n"
        files = self._files_from([
            ("core/main.py", "main"),
            ("core/services/validation.py", "svc"),
            ("data/models/requirement.py", "m1"),
            ("data/models/validation.py", "m2"),
            ("core/config/settings.py", "cfg"),
            ("tests/test_core.py", "t"),
            ("requirements.txt", manifest_content),
        ])
        evaluator = ScaffoldingEvaluator()
        result = evaluator.evaluate(
            specification=spec,
            files=files,
            manifest_paths=["requirements.txt"],
        )
        assert result.success is True
        assert result.artifact_count == 6
        assert result.manifest_count == 1
        assert result.module_count == 2
        assert result.external_dependency_count == 3
        assert result.requirement_traceability_coverage == pytest.approx(0.75)
        assert result.architecture_traceability_coverage == pytest.approx(5 / 6)
        assert result.task_traceability_coverage == pytest.approx(1.0)
        assert result.reproducible is True

    def test_evaluate_missing_manifest(self):
        spec = self._spec()
        files = self._files_from([
            ("core/main.py", "main"),
            ("core/services/validation.py", "svc"),
            ("data/models/requirement.py", "m1"),
            ("data/models/validation.py", "m2"),
            ("core/config/settings.py", "cfg"),
            ("tests/test_core.py", "t"),
        ])
        evaluator = ScaffoldingEvaluator()
        result = evaluator.evaluate(
            specification=spec,
            files=files,
            manifest_paths=["requirements.txt"],
        )
        assert result.success is False

    def test_evaluate_missing_artifact(self):
        spec = self._spec()
        files = self._files_from([
            ("core/main.py", "main"),
            ("requirements.txt", "x"),
        ])
        evaluator = ScaffoldingEvaluator()
        result = evaluator.evaluate(
            specification=spec,
            files=files,
            manifest_paths=["requirements.txt"],
        )
        assert result.success is False

    def test_evaluate_as_dict(self):
        spec = self._spec()
        files = self._files_from([("x.py", "x")])
        evaluator = ScaffoldingEvaluator()
        result = evaluator.evaluate(
            specification=spec,
            files=files,
        )
        d = result.as_dict()
        assert d["success"] is False
        assert d["artifact_count"] == 1
        assert d["manifest_count"] == 0
        assert "requirement_traceability_coverage" in d
        assert "generation_latency_ms" in d


# =====================================================================
# 8. Alembic single-head assertion (carried forward from 5.5E)
# =====================================================================

class TestAlembicHeadIntegrity:
    def test_no_new_alembic_head(self):
        """The alembic graph must have exactly one head: 7a3e5b91c2d4."""
        import re as _re
        versions_dir = (
            Path(__file__).resolve().parent.parent / "alembic" / "versions"
        )
        revisions: Dict[str, Optional[str]] = {}
        for path in versions_dir.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            rev_m = _re.search(
                r"revision[^\n]*=\s*['\"]([^'\"]+)['\"]", text
            )
            if not rev_m:
                continue
            rev = rev_m.group(1)
            down_m = _re.search(
                r"down_revision[^\n]*=\s*(?:['\"]([^'\"]+)['\"]|None)",
                text,
            )
            down = down_m.group(1) if (down_m and down_m.group(1)) else None
            revisions[rev] = down

        parents = {down for down in revisions.values() if down}
        assert parents.issubset(revisions), (
            "alembic graph references an unknown parent revision"
        )
        heads = set(revisions) - parents
        assert len(heads) == 1
        assert heads == {"7a3e5b91c2d4"}
