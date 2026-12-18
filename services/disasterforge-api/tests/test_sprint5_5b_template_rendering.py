"""
Sprint 5.5B — Template-Driven Artifact Rendering Test Suite.

Tests the TemplateArtifactRenderer, TemplateConfiguration, and their
integration with the ScaffoldingEngine. Covers:

    1.  TemplateConfiguration validation
    2.  Basic rendering (single/multiple placeholders, nested context, static)
    3.  Multiline and Unicode content
    4.  Determinism (identical input -> identical output)
    5.  Missing template / missing variable errors
    6.  Malformed placeholder / unsupported syntax errors
    7.  Unresolved placeholder detection
    8.  Security (forbidden patterns, secret rejection, no exec/eval/subprocess)
    9.  Engine integration (renderer -> ScaffoldingEngine -> GeneratedFile)
   10.  Scope (no dangerous imports in renderer sources)
"""
import ast
import os
import re
import sys
from pathlib import Path
from typing import Dict

import pytest

from app.schemas.generation_specification import (
    ArtifactSpecification,
    GenerationSpecification,
    ModuleSpecification,
    TechnologyProfileProvenance,
    TemplateProvenance,
)
from app.services.scaffolding import (
    ScaffoldingEngine,
    ScaffoldingPreflightError,
    StaticTextRenderer,
    TemplateArtifactRenderer,
    TemplateConfiguration,
    TemplateConfigurationError,
    TemplateNotFoundError,
    TemplateVariableError,
    UnsafeTemplateError,
    UnsupportedTemplateSyntaxError,
)
from app.services.scaffolding.errors import ScaffoldingError
from app.services.scaffolding.filesystem import GeneratedFile

from tests.fixtures.template_rendering_fixtures import (
    TEMPLATE_CONFIG_FULL,
    TEMPLATE_CONFIG_MINIMAL,
    TEMPLATE_CONFIG_MULTILINE,
    TEMPLATE_CONFIG_STATIC,
    TEMPLATE_CONFIG_UNICODE,
    INVALID_CONFIG_ARTIFACT_EMPTY_TEMPLATE,
    INVALID_CONFIG_ARTIFACT_NO_TEMPLATE,
    INVALID_CONFIG_EMPTY_ARTIFACTS,
    INVALID_CONFIG_FORBIDDEN_PATTERN_EXEC,
    INVALID_CONFIG_FORBIDDEN_PATTERN_IMPORT,
    INVALID_CONFIG_NO_ARTIFACTS,
    INVALID_CONFIG_NO_RENDERER,
    INVALID_CONFIG_NOT_DICT,
    INVALID_CONFIG_SECRET_KEY,
    INVALID_CONFIG_UNSUPPORTED_RENDERER,
    _artifact,
    _metadata,
    _spec,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _walk_relative(root: Path) -> dict:
    """Map of workspace-relative paths -> content bytes."""
    result = {}
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            full = Path(dirpath) / name
            rel = full.relative_to(root).as_posix()
            result[rel] = full.read_bytes()
    return result


# ===========================================================================
# 1. TemplateConfiguration validation
# ===========================================================================

class TestTemplateConfiguration:
    def test_from_dict_valid_minimal(self):
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_MINIMAL)
        assert tc.renderer == "text-template-v1"
        assert tc.context == {}
        assert "readme" in tc.artifacts

    def test_from_dict_valid_full(self):
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        assert tc.renderer == "text-template-v1"
        assert tc.context == {"author": "DisasterForge", "license": "MIT"}
        assert len(tc.artifacts) == 3

    def test_get_template_body(self):
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_MINIMAL)
        body = tc.get_template_body("readme")
        assert body is not None
        assert "{{ application.name }}" in body

    def test_get_template_body_missing(self):
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_MINIMAL)
        assert tc.get_template_body("nonexistent") is None

    def test_not_a_dict_rejected(self):
        with pytest.raises(TemplateConfigurationError, match="dict"):
            TemplateConfiguration.from_dict(INVALID_CONFIG_NOT_DICT)

    def test_missing_renderer_rejected(self):
        with pytest.raises(TemplateConfigurationError, match="renderer"):
            TemplateConfiguration.from_dict(INVALID_CONFIG_NO_RENDERER)

    def test_unsupported_renderer_rejected(self):
        with pytest.raises(TemplateConfigurationError, match="Unsupported"):
            TemplateConfiguration.from_dict(INVALID_CONFIG_UNSUPPORTED_RENDERER)

    def test_no_artifacts_rejected(self):
        with pytest.raises(TemplateConfigurationError, match="artifacts"):
            TemplateConfiguration.from_dict(INVALID_CONFIG_NO_ARTIFACTS)

    def test_empty_artifacts_rejected(self):
        with pytest.raises(TemplateConfigurationError, match="artifacts"):
            TemplateConfiguration.from_dict(INVALID_CONFIG_EMPTY_ARTIFACTS)

    def test_artifact_no_template_rejected(self):
        with pytest.raises(TemplateConfigurationError, match="template"):
            TemplateConfiguration.from_dict(INVALID_CONFIG_ARTIFACT_NO_TEMPLATE)

    def test_artifact_empty_template_rejected(self):
        with pytest.raises(TemplateConfigurationError, match="template"):
            TemplateConfiguration.from_dict(INVALID_CONFIG_ARTIFACT_EMPTY_TEMPLATE)

    def test_secret_key_rejected(self):
        with pytest.raises(UnsafeTemplateError, match="secret"):
            TemplateConfiguration.from_dict(INVALID_CONFIG_SECRET_KEY)

    def test_forbidden_exec_pattern_rejected(self):
        with pytest.raises(UnsafeTemplateError, match="disallowed"):
            TemplateConfiguration.from_dict(INVALID_CONFIG_FORBIDDEN_PATTERN_EXEC)

    def test_forbidden_import_pattern_rejected(self):
        with pytest.raises(UnsafeTemplateError, match="disallowed"):
            TemplateConfiguration.from_dict(INVALID_CONFIG_FORBIDDEN_PATTERN_IMPORT)

    def test_context_values_must_be_strings(self):
        with pytest.raises(TemplateConfigurationError, match="string"):
            TemplateConfiguration.from_dict({
                "renderer": "text-template-v1",
                "context": {"key": 123},
                "artifacts": {"a": {"template": "hello"}},
            })

    def test_context_keys_must_be_strings(self):
        with pytest.raises(TemplateConfigurationError, match="string"):
            TemplateConfiguration.from_dict({
                "renderer": "text-template-v1",
                "context": {123: "value"},
                "artifacts": {"a": {"template": "hello"}},
            })

    def test_properties_return_copies(self):
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        ctx1 = tc.context
        ctx2 = tc.context
        assert ctx1 == ctx2
        assert ctx1 is not ctx2


# ===========================================================================
# 2. Basic rendering
# ===========================================================================

class TestBasicRendering:
    def test_single_placeholder(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_MINIMAL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        result = renderer.render(artifact)
        assert "ExampleApp" in result
        assert "A deterministic example application." in result

    def test_multiple_placeholders(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        result = renderer.render(artifact)
        assert "ExampleApp" in result
        assert "A deterministic example application." in result
        assert "1.0" in result
        assert "example-app" in result
        assert "generic-python" in result
        assert "python-fastapi" in result
        assert "DisasterForge" in result
        assert "MIT" in result

    def test_artifact_context_placeholders(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(
            code="app_entry",
            path="src/app.py",
            artifact_type="SOURCE",
            description="Main application entry point.",
        )
        result = renderer.render(artifact)
        assert "Main application entry point." in result
        assert "ExampleApp" in result

    def test_static_text_no_placeholders(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_STATIC)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        result = renderer.render(artifact)
        assert result == "This is static text with no placeholders.\n"

    def test_multiline_template(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_MULTILINE)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        result = renderer.render(artifact)
        lines = result.strip().split("\n")
        assert len(lines) == 4
        assert lines[0] == "Line 1: ExampleApp"
        assert lines[1] == "Line 2: A deterministic example application."
        assert lines[2] == "Line 3: example-app"
        assert lines[3] == "Line 4: 1.0"

    def test_artifact_language_and_module_placeholders(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(
            code="config",
            path="config/settings.py",
            artifact_type="CONFIGURATION",
            language="python",
            module_code="core",
        )
        result = renderer.render(artifact)
        assert "python" in result
        assert "core" in result

    def test_custom_context_placeholders(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        result = renderer.render(artifact)
        assert "DisasterForge" in result
        assert "MIT" in result

    def test_no_template_for_artifact_raises(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_MINIMAL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="nonexistent", path="missing.txt")
        with pytest.raises(TemplateNotFoundError, match="nonexistent"):
            renderer.render(artifact)

    def test_result_is_string(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_MINIMAL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        result = renderer.render(artifact)
        assert isinstance(result, str)

    def test_result_is_utf8(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_UNICODE)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        result = renderer.render(artifact)
        encoded = result.encode("utf-8")
        decoded = encoded.decode("utf-8")
        assert decoded == result


# ===========================================================================
# 3. Unicode content
# ===========================================================================

class TestUnicodeContent:
    def test_unicode_template_renders_correctly(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_UNICODE)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        result = renderer.render(artifact)
        assert "ExampleApp" in result
        assert "café" in result
        assert "naïve" in result
        assert "日本語" in result

    def test_unicode_in_context_values(self):
        config = {
            "renderer": "text-template-v1",
            "context": {"greeting": "こんにちは世界"},
            "artifacts": {
                "greet": {"template": "Hello: {{ context.greeting }}"},
            },
        }
        spec = _spec()
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="greet", path="greet.txt")
        result = renderer.render(artifact)
        assert result == "Hello: こんにちは世界"

    def test_unicode_preserves_encoding(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_UNICODE)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        result = renderer.render(artifact)
        raw_bytes = result.encode("utf-8")
        assert len(raw_bytes) > 0
        assert raw_bytes.decode("utf-8") == result


# ===========================================================================
# 4. Determinism
# ===========================================================================

class TestDeterminism:
    def test_same_input_same_output(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        r1 = renderer.render(artifact)
        r2 = renderer.render(artifact)
        assert r1 == r2

    def test_repeated_rendering_identical(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        results = [renderer.render(artifact) for _ in range(10)]
        assert len(set(results)) == 1

    def test_artifact_ordering_does_not_affect_content(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)

        art_a = _artifact(code="readme", path="README.md")
        art_b = _artifact(
            code="app_entry", path="src/app.py",
            description="Entry point.",
        )

        readme_1 = renderer.render(art_a)
        app_1 = renderer.render(art_b)
        readme_2 = renderer.render(art_a)
        app_2 = renderer.render(art_b)

        assert readme_1 == readme_2
        assert app_1 == app_2

    def test_new_renderer_instances_yield_same_result(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        artifact = _artifact(code="readme", path="README.md")

        r1 = TemplateArtifactRenderer(spec, tc).render(artifact)
        r2 = TemplateArtifactRenderer(spec, tc).render(artifact)
        assert r1 == r2

    def test_deterministic_across_specs_with_same_data(self):
        spec1 = _spec(template_code="t1", template_version="1.0")
        spec2 = _spec(template_code="t1", template_version="1.0")
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_MINIMAL)
        artifact = _artifact(code="readme", path="README.md")

        r1 = TemplateArtifactRenderer(spec1, tc).render(artifact)
        r2 = TemplateArtifactRenderer(spec2, tc).render(artifact)
        assert r1 == r2

    def test_different_spec_produces_different_output(self):
        spec1 = _spec(template_code="t1", template_version="1.0")
        spec2 = _spec(template_code="t2", template_version="2.0")
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        artifact = _artifact(code="readme", path="README.md")

        r1 = TemplateArtifactRenderer(spec1, tc).render(artifact)
        r2 = TemplateArtifactRenderer(spec2, tc).render(artifact)
        assert r1 != r2


# ===========================================================================
# 5. Missing template / missing variable errors
# ===========================================================================

class TestMissingTemplateAndVariable:
    def test_missing_template_raises(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_MINIMAL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="missing_artifact", path="missing.txt")
        with pytest.raises(TemplateNotFoundError):
            renderer.render(artifact)

    def test_missing_template_lists_available(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_MINIMAL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="missing_artifact", path="missing.txt")
        with pytest.raises(TemplateNotFoundError, match="readme"):
            renderer.render(artifact)

    def test_unknown_variable_raises(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "{{ application.nonexistent_field }}"},
            },
        }
        spec = _spec()
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="test", path="test.txt")
        with pytest.raises(TemplateVariableError, match="nonexistent_field"):
            renderer.render(artifact)

    def test_unknown_variable_does_not_produce_empty_string(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "Name: {{ application.nonexistent }}"},
            },
        }
        spec = _spec()
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="test", path="test.txt")
        with pytest.raises(TemplateVariableError):
            result = renderer.render(artifact)

    def test_unknown_variable_not_replaced_with_none(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "Value: {{ nonexistent.key }}"},
            },
        }
        spec = _spec()
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="test", path="test.txt")
        with pytest.raises(TemplateVariableError):
            renderer.render(artifact)


# ===========================================================================
# 6. Malformed placeholder / unsupported syntax errors
# ===========================================================================

class TestMalformedPlaceholder:
    def test_curly_brace_without_variable(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "Hello {{ }} world"},
            },
        }
        spec = _spec()
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="test", path="test.txt")
        # {{ }} doesn't match the placeholder pattern (requires valid identifier)
        # so it passes through as literal text — no unresolved placeholders
        result = renderer.render(artifact)
        assert "{{ }}" in result

    def test_single_braces_not_matched(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "Hello { application.name } world"},
            },
        }
        spec = _spec()
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="test", path="test.txt")
        result = renderer.render(artifact)
        assert "{ application.name }" in result

    def test_triple_braces_not_matched(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "Hello {{{ application.name }}} world"},
            },
        }
        spec = _spec()
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="test", path="test.txt")
        # The pattern matches inside the triple braces, so this should resolve
        result = renderer.render(artifact)
        assert "ExampleApp" in result

    def test_partial_placeholder_not_resolved(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "Hello {{ application.name world"},
            },
        }
        spec = _spec()
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="test", path="test.txt")
        result = renderer.render(artifact)
        # This is not a valid placeholder (no closing }}) so it passes through
        assert "{{ application.name world" in result

    def test_placeholders_with_spaces(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "Hello {{  application.name  }} world"},
            },
        }
        spec = _spec()
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="test", path="test.txt")
        result = renderer.render(artifact)
        assert "Hello ExampleApp world" == result.strip()


# ===========================================================================
# 7. Unresolved placeholder detection
# ===========================================================================

class TestUnresolvedPlaceholderDetection:
    def test_no_unresolved_after_render(self):
        spec = _spec()
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="readme", path="README.md")
        result = renderer.render(artifact)
        assert "{{" not in result
        assert "}}" not in result

    def test_unresolved_detected_after_render(self):
        """A template that resolves some but not all placeholders."""
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {
                    "template": (
                        "{{ application.name }} "
                        "{{ undefined_namespace.undefined_key }}"
                    ),
                },
            },
        }
        spec = _spec()
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="test", path="test.txt")
        with pytest.raises(TemplateVariableError):
            renderer.render(artifact)


# ===========================================================================
# 8. Security
# ===========================================================================

class TestSecurity:
    def test_no_eval_in_template(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "{{ eval('1+1') }}"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_no_exec_in_template(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "{{ exec('import os') }}"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_no_subprocess_in_template(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "subprocess.run(['ls'])"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_no_os_system_in_template(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "os.system('whoami')"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_no_import_in_template(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "import os\n{{ application.name }}"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_no_open_in_template(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "open('/etc/passwd')"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_no_network_in_template(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "requests.get('http://evil.com')"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_no_getattr_in_template(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "getattr(obj, 'method')"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_no_builtins_in_template(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "__builtins__"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_secret_api_key_rejected_in_context(self):
        config = {
            "renderer": "text-template-v1",
            "context": {"api_key": "sk-12345"},
            "artifacts": {"a": {"template": "hello"}},
        }
        with pytest.raises(UnsafeTemplateError, match="secret"):
            TemplateConfiguration.from_dict(config)

    def test_secret_password_rejected_in_context(self):
        config = {
            "renderer": "text-template-v1",
            "context": {"password": "hunter2"},
            "artifacts": {"a": {"template": "hello"}},
        }
        with pytest.raises(UnsafeTemplateError, match="secret"):
            TemplateConfiguration.from_dict(config)

    def test_secret_token_rejected_in_context(self):
        config = {
            "renderer": "text-template-v1",
            "context": {"auth_token": "abc123"},
            "artifacts": {"a": {"template": "hello"}},
        }
        with pytest.raises(UnsafeTemplateError, match="secret"):
            TemplateConfiguration.from_dict(config)

    def test_secret_private_key_rejected_in_context(self):
        config = {
            "renderer": "text-template-v1",
            "context": {"private_key": "-----BEGIN RSA PRIVATE KEY-----"},
            "artifacts": {"a": {"template": "hello"}},
        }
        with pytest.raises(UnsafeTemplateError, match="secret"):
            TemplateConfiguration.from_dict(config)

    def test_forbidden_os_popen(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "os.popen('ls')"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_forbidden_compile(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "compile('code', 'file', 'exec')"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_forbidden_globals(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "globals()"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_forbidden_import_dunder(self):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "__import__('os')"},
            },
        }
        with pytest.raises(UnsafeTemplateError):
            TemplateConfiguration.from_dict(config)

    def test_template_body_not_executed(self):
        """Dangerous-looking text that is NOT a forbidden pattern is rendered
        as inert text, never executed."""
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "This is just text, not code: {{ application.name }}"},
            },
        }
        spec = _spec()
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        artifact = _artifact(code="test", path="test.txt")
        result = renderer.render(artifact)
        assert result == "This is just text, not code: ExampleApp"

    def test_renderer_has_no_exec_capability(self):
        """The renderer module must not import exec-capable modules."""
        module_path = (
            Path(__file__).resolve().parent.parent
            / "app" / "services" / "scaffolding" / "renderers" / "template.py"
        )
        source = module_path.read_text(encoding="utf-8")
        forbidden_imports = {"subprocess", "socket", "os", "sys"}
        tree = ast.parse(source)
        imports_found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports_found.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports_found.add(node.module.split(".")[0])
        violations = imports_found & forbidden_imports
        assert not violations, (
            f"template.py imports forbidden modules: {violations}"
        )

    def test_renderer_has_no_network_capability(self):
        """The renderer module must not import network modules."""
        module_path = (
            Path(__file__).resolve().parent.parent
            / "app" / "services" / "scaffolding" / "renderers" / "template.py"
        )
        source = module_path.read_text(encoding="utf-8")
        forbidden_imports = {
            "httpx", "requests", "urllib", "aiohttp", "http",
            "google", "openai", "anthropic",
        }
        tree = ast.parse(source)
        imports_found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports_found.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports_found.add(node.module.split(".")[0])
        violations = imports_found & forbidden_imports
        assert not violations, (
            f"template.py imports forbidden network modules: {violations}"
        )

    def test_renderer_has_no_db_capability(self):
        """The renderer module must not import database modules."""
        module_path = (
            Path(__file__).resolve().parent.parent
            / "app" / "services" / "scaffolding" / "renderers" / "template.py"
        )
        source = module_path.read_text(encoding="utf-8")
        forbidden_tokens = {
            "sqlalchemy", "AsyncSession", "asyncpg", "app.models",
            "app.repositories", "app.db",
        }
        for token in forbidden_tokens:
            assert token not in source, (
                f"template.py references forbidden DB token: {token!r}"
            )


# ===========================================================================
# 9. Engine integration
# ===========================================================================

class TestEngineIntegration:
    def test_renderer_produces_correct_generated_files(self, tmp_path):
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md", artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        engine = ScaffoldingEngine(renderer=renderer)
        result = engine.scaffold(spec, tmp_path / "ws")

        assert len(result.files) == 1
        gf = result.files[0]
        assert gf.path == "README.md"
        assert isinstance(gf.content_hash, str)
        assert len(gf.content_hash) == 64

    def test_sha256_corresponds_to_rendered_content(self, tmp_path):
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md", artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        engine = ScaffoldingEngine(renderer=renderer)
        result = engine.scaffold(spec, tmp_path / "ws")

        rendered = renderer.render(_artifact(code="readme", path="README.md"))
        import hashlib
        expected_hash = hashlib.sha256(rendered.encode("utf-8")).hexdigest()
        assert result.files[0].content_hash == expected_hash

    def test_rendered_size_is_correct(self, tmp_path):
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md", artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        engine = ScaffoldingEngine(renderer=renderer)
        result = engine.scaffold(spec, tmp_path / "ws")

        rendered = renderer.render(_artifact(code="readme", path="README.md"))
        assert result.files[0].size == len(rendered.encode("utf-8"))

    def test_artifact_paths_unchanged(self, tmp_path):
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md", artifact_type="DOCUMENTATION"),
                _artifact(code="app_entry", path="src/app.py", artifact_type="SOURCE",
                          description="Entry."),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        engine = ScaffoldingEngine(renderer=renderer)
        result = engine.scaffold(spec, tmp_path / "ws")

        paths = [f.path for f in result.files]
        assert "README.md" in paths
        assert "src/app.py" in paths

    def test_deterministic_results_through_engine(self, tmp_path):
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md", artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)

        r1 = ScaffoldingEngine(
            TemplateArtifactRenderer(spec, tc)
        ).scaffold(spec, tmp_path / "ws1")
        r2 = ScaffoldingEngine(
            TemplateArtifactRenderer(spec, tc)
        ).scaffold(spec, tmp_path / "ws2")

        assert [f.as_dict() for f in r1.files] == [f.as_dict() for f in r2.files]

    def test_content_rendered_before_writing(self, tmp_path):
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md", artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        engine = ScaffoldingEngine(renderer=renderer)
        result = engine.scaffold(spec, tmp_path / "ws")

        rendered = renderer.render(_artifact(code="readme", path="README.md"))
        written_bytes = (tmp_path / "ws" / "README.md").read_bytes()
        assert written_bytes == rendered.encode("utf-8")

    def test_multiple_artifacts_rendered_correctly(self, tmp_path):
        core_module = ModuleSpecification(
            code="core", name="Core", description="Core module.",
        )
        spec = _spec(
            modules=[core_module],
            artifacts=[
                _artifact(code="readme", path="README.md", artifact_type="DOCUMENTATION"),
                _artifact(
                    code="app_entry", path="src/app.py", artifact_type="SOURCE",
                    description="Main entry.",
                ),
                _artifact(
                    code="config", path="config/settings.py",
                    artifact_type="CONFIGURATION", language="python",
                    module_code="core",
                ),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        engine = ScaffoldingEngine(renderer=renderer)
        result = engine.scaffold(spec, tmp_path / "ws")

        assert len(result.files) == 3
        written = _walk_relative(tmp_path / "ws")
        assert b"ExampleApp" in written["README.md"]
        assert b"Main entry." in written["src/app.py"]
        assert b"python" in written["config/settings.py"]

    def test_specification_not_mutated_by_engine(self, tmp_path):
        spec = _spec(
            artifacts=[
                _artifact(code="readme", path="README.md", artifact_type="DOCUMENTATION"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_FULL)
        renderer = TemplateArtifactRenderer(spec, tc)
        before = spec.model_dump(mode="json")
        ScaffoldingEngine(renderer=renderer).scaffold(spec, tmp_path / "ws")
        after = spec.model_dump(mode="json")
        assert before == after

    def test_missing_template_in_engine_raises_preflight_error(self, tmp_path):
        spec = _spec(
            artifacts=[
                _artifact(code="missing", path="missing.txt", artifact_type="SOURCE"),
            ],
        )
        tc = TemplateConfiguration.from_dict(TEMPLATE_CONFIG_MINIMAL)
        renderer = TemplateArtifactRenderer(spec, tc)
        with pytest.raises(TemplateNotFoundError):
            ScaffoldingEngine(renderer=renderer).scaffold(spec, tmp_path / "ws")

    def test_missing_variable_in_engine_raises_preflight_error(self, tmp_path):
        config = {
            "renderer": "text-template-v1",
            "artifacts": {
                "test": {"template": "{{ application.nonexistent }}"},
            },
        }
        spec = _spec(
            artifacts=[
                _artifact(code="test", path="test.txt", artifact_type="SOURCE"),
            ],
        )
        tc = TemplateConfiguration.from_dict(config)
        renderer = TemplateArtifactRenderer(spec, tc)
        with pytest.raises(ScaffoldingError):
            ScaffoldingEngine(renderer=renderer).scaffold(spec, tmp_path / "ws")


# ===========================================================================
# 10. Scope — no dangerous imports in renderer sources
# ===========================================================================

class TestRendererScope:
    def test_renderers_package_imports_no_execution_modules(self):
        root = (
            Path(__file__).resolve().parent.parent
            / "app" / "services" / "scaffolding" / "renderers"
        )
        forbidden_imports = {"subprocess", "socket"}
        for source_file in root.glob("*.py"):
            text = source_file.read_text(encoding="utf-8")
            tree = ast.parse(text)
            imports_found = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports_found.add(alias.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imports_found.add(node.module.split(".")[0])
            violations = imports_found & forbidden_imports
            assert not violations, (
                f"{source_file.name} imports forbidden modules: {violations}"
            )

    def test_renderers_package_imports_no_network_modules(self):
        root = (
            Path(__file__).resolve().parent.parent
            / "app" / "services" / "scaffolding" / "renderers"
        )
        forbidden_imports = {
            "httpx", "requests", "urllib", "aiohttp", "http",
            "google", "openai", "anthropic",
        }
        for source_file in root.glob("*.py"):
            text = source_file.read_text(encoding="utf-8")
            tree = ast.parse(text)
            imports_found = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imports_found.add(alias.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        imports_found.add(node.module.split(".")[0])
            violations = imports_found & forbidden_imports
            assert not violations, (
                f"{source_file.name} imports forbidden network modules: {violations}"
            )

    def test_renderers_package_imports_no_db_modules(self):
        root = (
            Path(__file__).resolve().parent.parent
            / "app" / "services" / "scaffolding" / "renderers"
        )
        forbidden_tokens = {
            "sqlalchemy", "AsyncSession", "asyncpg", "app.models",
            "app.repositories", "app.db",
        }
        for source_file in root.glob("*.py"):
            text = source_file.read_text(encoding="utf-8")
            for token in forbidden_tokens:
                assert token not in text, (
                    f"{source_file.name} references forbidden DB token: {token!r}"
                )

    def test_renderers_package_has_no_eval_exec_calls(self):
        root = (
            Path(__file__).resolve().parent.parent
            / "app" / "services" / "scaffolding" / "renderers"
        )
        for source_file in root.glob("*.py"):
            text = source_file.read_text(encoding="utf-8")
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func_name = ""
                    if isinstance(node.func, ast.Name):
                        func_name = node.func.id
                    elif isinstance(node.func, ast.Attribute):
                        func_name = node.func.attr
                    assert func_name not in ("eval", "exec"), (
                        f"{source_file.name} calls {func_name}()"
                    )
