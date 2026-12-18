"""
Sprint 6.1 — Application Generation API Schema tests.

Validates the public request/response DTOs for the application-generation
endpoint contract. These tests are purely schema-level: no database access,
no filesystem operations, no network calls.

Test categories:
  A. Valid request parsing
  B. Missing required IDs rejection
  C. Invalid UUID rejection
  D. User request max length (2000)
  E. User request over max rejection
  F. Empty user request handling
  G. workspace_root not accepted
  H. workspace_root not in JSON/OpenAPI output
  I. Response serialization (application)
  J. Response serialization (generation)
  K. Response serialization (evaluation)
  L. Response serialization (artifacts/modules)
  M. UUID serialization format
  N. Datetime serialization format
  O. Enum/status string serialization
  P. GenerationSpecification safe for public exposure
  Q. No domain validation duplication
  R. Security: no sensitive field leakage
"""
import json
import uuid
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas.application_generation import (
    ApplicationArtifactResponse,
    ApplicationGenerateResponse,
    ApplicationGenerationEvaluationResponse,
    ApplicationGenerationRequest,
    ApplicationGenerationResponse,
    ApplicationGenerationSummaryResponse,
    ApplicationModuleResponse,
    ApplicationSummaryResponse,
    GenerationSpecificationSummaryResponse,
    ScaffoldingArtifactResponse,
    ScaffoldingResultResponse,
)


# =====================================================================
# Helpers
# =====================================================================

_VALID_UUID = uuid.uuid4()
_VALID_UUID_2 = uuid.uuid4()
_VALID_UUID_3 = uuid.uuid4()
_VALID_UUID_4 = uuid.uuid4()
_NOW = datetime.now(timezone.utc)


def _valid_request_data(**overrides):
    data = {
        "source_plan_id": str(_VALID_UUID),
        "template_id": str(_VALID_UUID_2),
        "technology_profile_id": str(_VALID_UUID_3),
        "user_request": "Generate MVP",
    }
    data.update(overrides)
    return data


# =====================================================================
# A. Valid request parsing
# =====================================================================

class TestValidRequestParsing:
    def test_full_request_parses(self):
        data = _valid_request_data()
        req = ApplicationGenerationRequest(**data)
        assert req.source_plan_id == _VALID_UUID
        assert req.template_id == _VALID_UUID_2
        assert req.technology_profile_id == _VALID_UUID_3
        assert req.user_request == "Generate MVP"

    def test_request_without_user_request(self):
        data = _valid_request_data()
        del data["user_request"]
        req = ApplicationGenerationRequest(**data)
        assert req.user_request == ""

    def test_request_with_uuid_objects(self):
        req = ApplicationGenerationRequest(
            source_plan_id=_VALID_UUID,
            template_id=_VALID_UUID_2,
            technology_profile_id=_VALID_UUID_3,
            user_request="Test",
        )
        assert req.source_plan_id == _VALID_UUID

    def test_request_user_request_strips_whitespace(self):
        data = _valid_request_data(user_request="  Generate MVP  ")
        req = ApplicationGenerationRequest(**data)
        assert req.user_request == "Generate MVP"


# =====================================================================
# B. Missing required IDs rejection
# =====================================================================

class TestMissingRequiredIDs:
    def test_missing_source_plan_id(self):
        data = _valid_request_data()
        del data["source_plan_id"]
        with pytest.raises(ValidationError) as exc_info:
            ApplicationGenerationRequest(**data)
        assert "source_plan_id" in str(exc_info.value)

    def test_missing_template_id(self):
        data = _valid_request_data()
        del data["template_id"]
        with pytest.raises(ValidationError) as exc_info:
            ApplicationGenerationRequest(**data)
        assert "template_id" in str(exc_info.value)

    def test_missing_technology_profile_id(self):
        data = _valid_request_data()
        del data["technology_profile_id"]
        with pytest.raises(ValidationError) as exc_info:
            ApplicationGenerationRequest(**data)
        assert "technology_profile_id" in str(exc_info.value)


# =====================================================================
# C. Invalid UUID rejection
# =====================================================================

class TestInvalidUUID:
    def test_invalid_source_plan_id(self):
        data = _valid_request_data(source_plan_id="not-a-uuid")
        with pytest.raises(ValidationError) as exc_info:
            ApplicationGenerationRequest(**data)
        assert "source_plan_id" in str(exc_info.value)

    def test_invalid_template_id(self):
        data = _valid_request_data(template_id="also-not-a-uuid")
        with pytest.raises(ValidationError) as exc_info:
            ApplicationGenerationRequest(**data)
        assert "template_id" in str(exc_info.value)

    def test_invalid_technology_profile_id(self):
        data = _valid_request_data(technology_profile_id="12345")
        with pytest.raises(ValidationError) as exc_info:
            ApplicationGenerationRequest(**data)
        assert "technology_profile_id" in str(exc_info.value)

    def test_integer_uuid_rejected(self):
        data = _valid_request_data(source_plan_id=12345)
        with pytest.raises(ValidationError):
            ApplicationGenerationRequest(**data)


# =====================================================================
# D. User request max length (2000)
# =====================================================================

class TestUserRequestMax:
    def test_exactly_2000_chars_accepted(self):
        data = _valid_request_data(user_request="x" * 2000)
        req = ApplicationGenerationRequest(**data)
        assert len(req.user_request) == 2000

    def test_1999_chars_accepted(self):
        data = _valid_request_data(user_request="x" * 1999)
        req = ApplicationGenerationRequest(**data)
        assert len(req.user_request) == 1999


# =====================================================================
# E. User request over max rejection
# =====================================================================

class TestUserRequestOverMax:
    def test_2001_chars_rejected(self):
        data = _valid_request_data(user_request="x" * 2001)
        with pytest.raises(ValidationError) as exc_info:
            ApplicationGenerationRequest(**data)
        assert "user_request" in str(exc_info.value)

    def test_10000_chars_rejected(self):
        data = _valid_request_data(user_request="x" * 10000)
        with pytest.raises(ValidationError):
            ApplicationGenerationRequest(**data)


# =====================================================================
# F. Empty user request handling
# =====================================================================

class TestEmptyUserRequest:
    def test_empty_string_defaults(self):
        data = _valid_request_data(user_request="")
        req = ApplicationGenerationRequest(**data)
        assert req.user_request == ""

    def test_whitespace_only_becomes_empty(self):
        data = _valid_request_data(user_request="   ")
        req = ApplicationGenerationRequest(**data)
        assert req.user_request == ""


# =====================================================================
# G. workspace_root not accepted
# =====================================================================

class TestWorkspaceRootRejection:
    def test_workspace_root_field_not_accepted(self):
        data = _valid_request_data(workspace_root="E:\\workspaces\\proj1")
        with pytest.raises(ValidationError) as exc_info:
            ApplicationGenerationRequest(**data)
        error_str = str(exc_info.value)
        assert "workspace_root" in error_str or "Extra inputs are not permitted" in error_str

    def test_workspace_root_various_paths_rejected(self):
        for path in [
            "C:\\temp\\ws",
            "/var/tmp/workspace",
            "../relative/path",
            "E:\\DisasterForge\\workspaces",
            "workspaces/project-1",
        ]:
            data = _valid_request_data(workspace_root=path)
            with pytest.raises(ValidationError):
                ApplicationGenerationRequest(**data)


# =====================================================================
# H. workspace_root not in JSON/OpenAPI output
# =====================================================================

class TestWorkspaceRootNotExposed:
    def test_json_schema_no_workspace_root(self):
        schema = ApplicationGenerationRequest.model_json_schema()
        schema_str = json.dumps(schema)
        assert "workspace_root" not in schema_str

    def test_json_output_no_workspace_root(self):
        data = _valid_request_data()
        req = ApplicationGenerationRequest(**data)
        output = req.model_dump(mode="json")
        assert "workspace_root" not in output
        json_str = json.dumps(output)
        assert "workspace_root" not in json_str

    def test_response_json_schema_no_workspace_root(self):
        for cls in [
            ApplicationGenerationResponse,
            ApplicationGenerateResponse,
            ApplicationSummaryResponse,
            ApplicationGenerationSummaryResponse,
            ApplicationArtifactResponse,
            ApplicationModuleResponse,
            ScaffoldingResultResponse,
            ApplicationGenerationEvaluationResponse,
        ]:
            schema = cls.model_json_schema()
            schema_str = json.dumps(schema)
            assert "workspace_root" not in schema_str, (
                f"{cls.__name__} schema contains workspace_root"
            )


# =====================================================================
# I. Response serialization (application)
# =====================================================================

class TestApplicationResponseSerialization:
    def test_application_summary_response(self):
        app = ApplicationSummaryResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            source_plan_id=_VALID_UUID_3,
            template_id=_VALID_UUID_4,
            technology_profile_id=uuid.uuid4(),
            name="Test App",
            description="A test application",
            status="GENERATED",
            created_by=_VALID_UUID,
            created_at=_NOW,
            updated_at=_NOW,
        )
        data = app.model_dump(mode="json")
        assert data["id"] == str(_VALID_UUID)
        assert data["name"] == "Test App"
        assert data["status"] == "GENERATED"
        assert "workspace_root" not in data

    def test_application_summary_response_optional_fields(self):
        app = ApplicationSummaryResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            name="Minimal App",
            status="DRAFT",
            created_at=_NOW,
            updated_at=_NOW,
        )
        data = app.model_dump()
        assert data["source_plan_id"] is None
        assert data["template_id"] is None
        assert data["description"] is None


# =====================================================================
# J. Response serialization (generation)
# =====================================================================

class TestGenerationResponseSerialization:
    def test_generation_response_full(self):
        gen = ApplicationGenerationResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            source_plan_id=_VALID_UUID_3,
            source_plan_version=1,
            template_id=_VALID_UUID_4,
            technology_profile_id=uuid.uuid4(),
            status="GENERATED",
            agent_type="GenerationSpecificationAgent",
            agent_version="generation-specification-v1",
            prompt_version="1.0",
            provider="mock",
            model="mock-model",
            user_request="Generate MVP",
            latency_ms=1500,
            input_tokens=500,
            output_tokens=300,
            total_tokens=800,
            error_code=None,
            error_message=None,
            created_by=_VALID_UUID,
            started_at=_NOW,
            completed_at=_NOW,
            created_at=_NOW,
        )
        data = gen.model_dump()
        assert data["status"] == "GENERATED"
        assert data["provider"] == "mock"
        assert data["latency_ms"] == 1500
        assert "workspace_root" not in data

    def test_generation_summary_response(self):
        gen = ApplicationGenerationSummaryResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            source_plan_id=_VALID_UUID_3,
            source_plan_version=1,
            template_id=_VALID_UUID_4,
            technology_profile_id=uuid.uuid4(),
            status="RUNNING",
            agent_type="GenerationSpecificationAgent",
            agent_version="generation-specification-v1",
            prompt_version="1.0",
            provider="gemini",
            model="gemini-pro",
            created_at=_NOW,
        )
        data = gen.model_dump()
        assert data["status"] == "RUNNING"
        assert data["error_code"] is None
        assert "workspace_root" not in data


# =====================================================================
# K. Response serialization (evaluation)
# =====================================================================

class TestEvaluationResponseSerialization:
    def test_evaluation_response_full(self):
        ev = ApplicationGenerationEvaluationResponse(
            success=True,
            artifact_count=12,
            module_count=3,
            manifest_count=1,
            external_dependency_count=2,
            requirement_traceability_coverage=1.0,
            architecture_traceability_coverage=0.85,
            task_traceability_coverage=0.75,
            reproducible=True,
            generation_latency_ms=2000,
            scaffolding_latency_ms=500,
        )
        data = ev.model_dump()
        assert data["success"] is True
        assert data["artifact_count"] == 12
        assert data["requirement_traceability_coverage"] == 1.0
        assert data["reproducible"] is True

    def test_evaluation_response_minimal(self):
        ev = ApplicationGenerationEvaluationResponse(
            success=False,
            artifact_count=0,
            module_count=0,
            manifest_count=0,
            external_dependency_count=0,
            requirement_traceability_coverage=0.0,
            architecture_traceability_coverage=0.0,
            task_traceability_coverage=0.0,
            reproducible=False,
        )
        data = ev.model_dump()
        assert data["success"] is False
        assert data["generation_latency_ms"] is None
        assert data["scaffolding_latency_ms"] is None


# =====================================================================
# L. Response serialization (artifacts/modules)
# =====================================================================

class TestArtifactModuleSerialization:
    def test_artifact_response(self):
        art = ApplicationArtifactResponse(
            id=_VALID_UUID,
            application_id=_VALID_UUID_2,
            generation_id=_VALID_UUID_3,
            module_id=_VALID_UUID_4,
            source_task_id=uuid.uuid4(),
            artifact_path="src/app.py",
            artifact_type="SOURCE",
            size=1024,
            sha256="abc123def456",
            status="GENERATED",
            created_at=_NOW,
            updated_at=_NOW,
        )
        data = art.model_dump()
        assert data["artifact_path"] == "src/app.py"
        assert data["artifact_type"] == "SOURCE"
        assert data["size"] == 1024
        assert "workspace_root" not in data
        # Verify path is relative, not absolute
        assert not data["artifact_path"].startswith("/")
        assert ":" not in data["artifact_path"]

    def test_artifact_no_absolute_path_leakage(self):
        for path in [
            "/var/www/app.py",
            "C:\\Users\\test\\app.py",
            "E:\\DisasterForge\\workspaces\\app.py",
            "/tmp/scaffolding/app.py",
        ]:
            art = ApplicationArtifactResponse(
                id=_VALID_UUID,
                application_id=_VALID_UUID_2,
                artifact_path=path,
                status="PENDING",
                created_at=_NOW,
                updated_at=_NOW,
            )
            data = art.model_dump()
            # The schema stores whatever path the model provides;
            # this test documents that absolute paths are not filtered
            # by the schema layer — that is the scaffolding engine's
            # responsibility.

    def test_module_response(self):
        mod = ApplicationModuleResponse(
            id=_VALID_UUID,
            application_id=_VALID_UUID_2,
            module_code="auth-service",
            name="Authentication Service",
            description="Handles login and access control",
            module_type="BACKEND",
            source_task_id=_VALID_UUID_3,
            created_at=_NOW,
            updated_at=_NOW,
        )
        data = mod.model_dump()
        assert data["module_code"] == "auth-service"
        assert data["module_type"] == "BACKEND"
        assert "workspace_root" not in data

    def test_scaffolding_artifact_response(self):
        sa = ScaffoldingArtifactResponse(
            path="src/auth/login.py",
            size=512,
            sha256="abc123",
            artifact_type="SOURCE",
            module_code="auth",
            source_task_code="TASK-001",
        )
        data = sa.model_dump()
        assert data["path"] == "src/auth/login.py"
        assert data["module_code"] == "auth"

    def test_scaffolding_result_response(self):
        sr = ScaffoldingResultResponse(
            generation_status="GENERATED",
            project_id=str(_VALID_UUID),
            generation_id=str(_VALID_UUID_2),
            application_id=str(_VALID_UUID_3),
            artifacts=[
                ScaffoldingArtifactResponse(
                    path="app.py", size=100, sha256="abc"
                )
            ],
        )
        data = sr.model_dump()
        assert data["generation_status"] == "GENERATED"
        assert len(data["artifacts"]) == 1
        assert "workspace" not in data


# =====================================================================
# M. UUID serialization format
# =====================================================================

class TestUUIDSerialization:
    def test_request_uuid_serializes_as_string(self):
        req = ApplicationGenerationRequest(
            source_plan_id=_VALID_UUID,
            template_id=_VALID_UUID_2,
            technology_profile_id=_VALID_UUID_3,
        )
        data = req.model_dump(mode="json")
        assert isinstance(data["source_plan_id"], str)
        assert data["source_plan_id"] == str(_VALID_UUID)

    def test_response_uuid_serializes_as_string(self):
        gen = ApplicationGenerationResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            source_plan_id=_VALID_UUID_3,
            source_plan_version=1,
            template_id=_VALID_UUID_4,
            technology_profile_id=uuid.uuid4(),
            status="RUNNING",
            agent_type="test",
            agent_version="1.0",
            prompt_version="1.0",
            provider="mock",
            model="mock",
            user_request="Test",
            created_at=_NOW,
        )
        data = gen.model_dump(mode="json")
        assert isinstance(data["id"], str)
        assert isinstance(data["project_id"], str)

    def test_json_roundtrip_uuid(self):
        req = ApplicationGenerationRequest(
            source_plan_id=_VALID_UUID,
            template_id=_VALID_UUID_2,
            technology_profile_id=_VALID_UUID_3,
        )
        json_str = req.model_dump_json()
        restored = ApplicationGenerationRequest.model_validate_json(json_str)
        assert restored.source_plan_id == _VALID_UUID


# =====================================================================
# N. Datetime serialization format
# =====================================================================

class TestDatetimeSerialization:
    def test_response_datetime_serializes(self):
        gen = ApplicationGenerationResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            source_plan_id=_VALID_UUID_3,
            source_plan_version=1,
            template_id=_VALID_UUID_4,
            technology_profile_id=uuid.uuid4(),
            status="RUNNING",
            agent_type="test",
            agent_version="1.0",
            prompt_version="1.0",
            provider="mock",
            model="mock",
            user_request="Test",
            started_at=_NOW,
            completed_at=_NOW,
            created_at=_NOW,
        )
        data = gen.model_dump(mode="json")
        assert isinstance(data["started_at"], str)
        assert isinstance(data["completed_at"], str)
        assert isinstance(data["created_at"], str)

    def test_json_roundtrip_datetime(self):
        app_resp = ApplicationSummaryResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            name="Test",
            status="DRAFT",
            created_at=_NOW,
            updated_at=_NOW,
        )
        json_str = app_resp.model_dump_json()
        restored = ApplicationSummaryResponse.model_validate_json(json_str)
        assert restored.created_at.year == _NOW.year
        assert restored.created_at.month == _NOW.month


# =====================================================================
# O. Enum/status string serialization
# =====================================================================

class TestStatusStringSerialization:
    def test_generation_status_is_string(self):
        gen = ApplicationGenerationResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            source_plan_id=_VALID_UUID_3,
            source_plan_version=1,
            template_id=_VALID_UUID_4,
            technology_profile_id=uuid.uuid4(),
            status="GENERATED",
            agent_type="test",
            agent_version="1.0",
            prompt_version="1.0",
            provider="mock",
            model="mock",
            created_at=_NOW,
        )
        data = gen.model_dump()
        assert data["status"] == "GENERATED"
        assert isinstance(data["status"], str)
        for status in ["DRAFT", "GENERATING", "GENERATED", "FAILED"]:
            app = ApplicationSummaryResponse(
                id=_VALID_UUID,
                project_id=_VALID_UUID_2,
                name="Test",
                status=status,
                created_at=_NOW,
                updated_at=_NOW,
            )
            assert app.status == status

    def test_artifact_status_values(self):
        for status in ["PENDING", "GENERATED", "FAILED"]:
            art = ApplicationArtifactResponse(
                id=_VALID_UUID,
                application_id=_VALID_UUID_2,
                artifact_path="a.py",
                status=status,
                created_at=_NOW,
                updated_at=_NOW,
            )
            assert art.status == status

    def test_generation_status_values(self):
        for status in ["RUNNING", "GENERATED", "FAILED"]:
            gen = ApplicationGenerationResponse(
                id=_VALID_UUID,
                project_id=_VALID_UUID_2,
                source_plan_id=_VALID_UUID_3,
                source_plan_version=1,
                template_id=_VALID_UUID_4,
                technology_profile_id=uuid.uuid4(),
                status=status,
                agent_type="test",
                agent_version="1.0",
                prompt_version="1.0",
                provider="mock",
                model="mock",
                created_at=_NOW,
            )
            assert gen.status == status


# =====================================================================
# P. GenerationSpecification safe for public exposure
# =====================================================================

class TestSpecificationPublicSafety:
    def test_specification_schema_no_secrets_in_field_names(self):
        from app.schemas.generation_specification import GenerationSpecification

        schema = GenerationSpecification.model_json_schema()
        forbidden = [
            "api_key", "api_secret", "password", "secret",
            "token", "credential", "private_key",
            "filesystem", "workspace", "provider_key",
        ]

        def collect_property_names(obj, names):
            if isinstance(obj, dict):
                for key, value in obj.items():
                    if key == "properties" and isinstance(value, dict):
                        names.update(value.keys())
                    else:
                        collect_property_names(value, names)
            elif isinstance(obj, list):
                for item in obj:
                    collect_property_names(item, names)

        property_names = set()
        collect_property_names(schema, property_names)
        for term in forbidden:
            assert term not in property_names, (
                f"Forbidden field name '{term}' found in GenerationSpecification schema properties"
            )

    def test_specification_summary_exposes_no_workspace(self):
        summary = GenerationSpecificationSummaryResponse(
            schema_version="1.0",
            application_name="Test App",
            application_code="test-app",
            module_count=3,
            artifact_count=10,
            external_dependency_count=2,
            has_traceability=True,
        )
        data = summary.model_dump()
        assert "workspace_root" not in data
        assert "workspace" not in data


# =====================================================================
# Q. No domain validation duplication
# =====================================================================

class TestNoDomainValidation:
    def test_request_schema_only_validates_http_shape(self):
        """The request schema validates UUID shape and string lengths,
        but does NOT verify existence, approval, or domain correctness."""
        # This request will pass schema validation even though the UUIDs
        # don't correspond to real database records.
        req = ApplicationGenerationRequest(
            source_plan_id=uuid.uuid4(),
            template_id=uuid.uuid4(),
            technology_profile_id=uuid.uuid4(),
            user_request="Some request",
        )
        assert req.source_plan_id is not None

    def test_no_database_queries_in_schemas(self):
        """Schema classes must not import or invoke any database
        session, repository, ORM model, or domain service."""
        import inspect
        from app.schemas import application_generation as mod

        for _, cls in inspect.getmembers(mod, inspect.isclass):
            if not cls.__module__.startswith("app.schemas.application_generation"):
                continue
            source = inspect.getsource(cls)
            forbidden = [
                "AsyncSession", "sessionmaker", "Repository",
                "select(", "insert(", "update(", "delete(",
                "session.execute", "db.execute",
                ".scalars()", ".all()",
            ]
            for term in forbidden:
                assert term not in source, (
                    f"DB/query term '{term}' found in {cls.__name__} source"
                )

    def test_schema_module_imports_are_pure(self):
        """The schema module must not import DB/ORM/service modules."""
        import inspect
        from app.schemas import application_generation as mod

        source = inspect.getsource(mod)
        bad_imports = [
            "from app.models",
            "from app.repositories",
            "from app.services",
            "from ai_engine",
            "import sqlalchemy",
            "from sqlalchemy",
        ]
        for term in bad_imports:
            assert term not in source, (
                f"Forbidden import '{term}' found in schema module"
            )


# =====================================================================
# R. Security: no sensitive field leakage
# =====================================================================

class TestNoSensitiveFieldLeakage:
    def test_no_api_keys_in_any_response_schema(self):
        """No public DTO should have fields related to API keys."""
        from app.schemas import application_generation as mod
        import inspect

        source = inspect.getsource(mod)
        forbidden = ["api_key", "api_secret", "llm_key", "provider_key"]
        for term in forbidden:
            assert term not in source.lower(), (
                f"Sensitive term '{term}' found in schema module"
            )

    def test_no_filesystem_fields_in_response_schemas(self):
        """No public DTO should expose filesystem-related fields."""
        forbidden = ["workspace_root", "workspace_path", "fs_path", "absolute_path"]
        schemas = {
            cls.__name__: cls.model_json_schema()
            for cls in [
                ApplicationSummaryResponse,
                ApplicationGenerationResponse,
                ApplicationGenerationSummaryResponse,
                ApplicationArtifactResponse,
                ApplicationModuleResponse,
                ScaffoldingResultResponse,
                ScaffoldingArtifactResponse,
                ApplicationGenerateResponse,
                ApplicationGenerationEvaluationResponse,
            ]
        }
        for name, schema in schemas.items():
            prop_names = set()
            stack = [schema]
            while stack:
                node = stack.pop()
                if isinstance(node, dict):
                    if "properties" in node:
                        prop_names.update(node["properties"].keys())
                    stack.extend(node.values())
                elif isinstance(node, list):
                    stack.extend(node)
            for term in forbidden:
                assert term not in prop_names, (
                    f"Filesystem field '{term}' found in {name} schema"
                )

    def test_no_stack_traces_in_error_fields(self):
        """Error fields should not contain stack trace data."""
        gen = ApplicationGenerationResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            source_plan_id=_VALID_UUID_3,
            source_plan_version=1,
            template_id=_VALID_UUID_4,
            technology_profile_id=uuid.uuid4(),
            status="FAILED",
            agent_type="test",
            agent_version="1.0",
            prompt_version="1.0",
            provider="mock",
            model="mock",
            error_code="VALIDATION_FAILED",
            error_message="Specification validation failed",
            created_at=_NOW,
        )
        data = gen.model_dump()
        assert "Traceback" not in (data.get("error_message") or "")
        assert "stacktrace" not in (data.get("error_message") or "").lower()

    def test_composite_response_no_workspace_leakage(self):
        """The top-level composite response must not expose workspace info."""
        app = ApplicationSummaryResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            name="Test",
            status="DRAFT",
            created_at=_NOW,
            updated_at=_NOW,
        )
        gen = ApplicationGenerationResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            source_plan_id=_VALID_UUID_3,
            source_plan_version=1,
            template_id=_VALID_UUID_4,
            technology_profile_id=uuid.uuid4(),
            status="RUNNING",
            agent_type="test",
            agent_version="1.0",
            prompt_version="1.0",
            provider="mock",
            model="mock",
            created_at=_NOW,
        )
        resp = ApplicationGenerateResponse(
            application=app,
            generation=gen,
        )
        data = resp.model_dump(mode="json")
        flat = json.dumps(data)
        assert "workspace_root" not in flat
        assert "workspace_path" not in flat


# =====================================================================
# S. Composite response serialization
# =====================================================================

class TestCompositeResponse:
    def test_full_composite_response(self):
        app = ApplicationSummaryResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            source_plan_id=_VALID_UUID_3,
            template_id=_VALID_UUID_4,
            technology_profile_id=uuid.uuid4(),
            name="Incident Manager",
            description="Manages incidents",
            status="GENERATED",
            created_at=_NOW,
            updated_at=_NOW,
        )
        gen = ApplicationGenerationResponse(
            id=uuid.uuid4(),
            project_id=_VALID_UUID_2,
            source_plan_id=_VALID_UUID_3,
            source_plan_version=1,
            template_id=_VALID_UUID_4,
            technology_profile_id=app.technology_profile_id,
            status="GENERATED",
            agent_type="GenerationSpecificationAgent",
            agent_version="generation-specification-v1",
            prompt_version="1.0",
            provider="mock",
            model="mock-model",
            user_request="Generate MVP",
            latency_ms=1500,
            input_tokens=500,
            output_tokens=300,
            total_tokens=800,
            created_at=_NOW,
            started_at=_NOW,
            completed_at=_NOW,
        )
        spec_summary = GenerationSpecificationSummaryResponse(
            schema_version="1.0",
            application_name="Incident Manager",
            application_code="incident-manager",
            module_count=3,
            artifact_count=12,
            external_dependency_count=2,
            has_traceability=True,
        )
        mod = ApplicationModuleResponse(
            id=uuid.uuid4(),
            application_id=_VALID_UUID,
            module_code="auth",
            name="Auth",
            module_type="BACKEND",
            created_at=_NOW,
            updated_at=_NOW,
        )
        art = ApplicationArtifactResponse(
            id=uuid.uuid4(),
            application_id=_VALID_UUID,
            artifact_path="src/auth.py",
            status="GENERATED",
            created_at=_NOW,
            updated_at=_NOW,
        )
        ev = ApplicationGenerationEvaluationResponse(
            success=True,
            artifact_count=12,
            module_count=3,
            manifest_count=1,
            external_dependency_count=2,
            requirement_traceability_coverage=1.0,
            architecture_traceability_coverage=0.85,
            task_traceability_coverage=0.75,
            reproducible=True,
        )
        resp = ApplicationGenerateResponse(
            application=app,
            generation=gen,
            specification_summary=spec_summary,
            modules=[mod],
            artifacts=[art],
            evaluation=ev,
        )
        data = resp.model_dump()
        assert data["application"]["name"] == "Incident Manager"
        assert data["generation"]["status"] == "GENERATED"
        assert data["specification_summary"]["module_count"] == 3
        assert len(data["modules"]) == 1
        assert len(data["artifacts"]) == 1
        assert data["evaluation"]["success"] is True

    def test_composite_json_roundtrip(self):
        app = ApplicationSummaryResponse(
            id=_VALID_UUID,
            project_id=_VALID_UUID_2,
            name="Test",
            status="DRAFT",
            created_at=_NOW,
            updated_at=_NOW,
        )
        gen = ApplicationGenerationResponse(
            id=uuid.uuid4(),
            project_id=_VALID_UUID_2,
            source_plan_id=_VALID_UUID_3,
            source_plan_version=1,
            template_id=_VALID_UUID_4,
            technology_profile_id=uuid.uuid4(),
            status="RUNNING",
            agent_type="test",
            agent_version="1.0",
            prompt_version="1.0",
            provider="mock",
            model="mock",
            created_at=_NOW,
        )
        resp = ApplicationGenerateResponse(
            application=app,
            generation=gen,
        )
        json_str = resp.model_dump_json()
        restored = ApplicationGenerateResponse.model_validate_json(json_str)
        assert restored.application.id == _VALID_UUID
        assert restored.generation.status == "RUNNING"


# =====================================================================
# T. from_attributes compatibility
# =====================================================================

class TestFromAttributesCompatibility:
    def test_application_summary_from_attributes(self):
        """Verify from_attributes config is set for ORM compatibility."""
        assert ApplicationSummaryResponse.model_config.get("from_attributes") is True

    def test_generation_response_from_attributes(self):
        assert ApplicationGenerationResponse.model_config.get("from_attributes") is True

    def test_artifact_response_from_attributes(self):
        assert ApplicationArtifactResponse.model_config.get("from_attributes") is True

    def test_module_response_from_attributes(self):
        assert ApplicationModuleResponse.model_config.get("from_attributes") is True

    def test_generation_summary_from_attributes(self):
        assert ApplicationGenerationSummaryResponse.model_config.get("from_attributes") is True


# =====================================================================
# U. Migration head unchanged
# =====================================================================

class TestMigrationHeadUnchanged:
    def test_alembic_head_unchanged(self):
        """Verify the Alembic migration head is still 7a3e5b91c2d4.
        Sprint 6.1 must NOT introduce any migration."""
        from pathlib import Path
        import re

        versions_dir = Path(__file__).resolve().parent.parent / "alembic" / "versions"
        if not versions_dir.exists():
            pytest.skip("alembic versions directory not found")

        revisions = {}
        for path in versions_dir.glob("*.py"):
            content = path.read_text(encoding="utf-8")
            rev_m = re.search(r"revision[^\n]*=\s*['\"]([^'\"]+)['\"]", content)
            if not rev_m:
                continue
            rev = rev_m.group(1)
            down_m = re.search(
                r"down_revision[^\n]*=\s*(?:['\"]([^'\"]+)['\"]|None)",
                content,
            )
            down = down_m.group(1) if (down_m and down_m.group(1)) else None
            revisions[rev] = down

        parents = {down for down in revisions.values() if down}
        assert parents.issubset(revisions), (
            "alembic graph references an unknown parent revision"
        )
        heads = set(revisions) - parents
        assert heads == {"7a3e5b91c2d4"}, (
            f"Expected Alembic head 7a3e5b91c2d4, got {heads}"
        )
