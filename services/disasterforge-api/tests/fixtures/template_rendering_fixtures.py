"""
Sprint 5.5B — Deterministic Template-Driven Rendering Fixtures.

Provides reusable canonical fixtures for testing the TemplateArtifactRenderer.
All fixtures are:
  - Deterministic (no random values, timestamps, UUIDs)
  - Generic (no domain-specific naming)
  - Stable across repeated invocations
  - Secret-free
"""
from typing import Any, Dict, Optional

from app.schemas.generation_specification import (
    ApplicationMetadata,
    ArtifactSpecification,
    GenerationSpecification,
    ModuleSpecification,
    TechnologyProfileProvenance,
    TemplateProvenance,
)


# =====================================================================
# Canonical ApplicationMetadata
# =====================================================================

def _metadata(
    name: str = "ExampleApp",
    description: str = "A deterministic example application.",
    code: str = "example-app",
    version: str = "1.0",
) -> ApplicationMetadata:
    return ApplicationMetadata(
        name=name,
        description=description,
        code=code,
        version=version,
    )


# =====================================================================
# Canonical GenerationSpecification
# =====================================================================

def _spec(
    artifacts: Optional[list] = None,
    modules: Optional[list] = None,
    template_code: str = "generic-python",
    template_version: str = "1.0",
    profile_code: str = "python-fastapi",
    profile_version: str = "1.0",
) -> GenerationSpecification:
    return GenerationSpecification(
        schema_version="1.0",
        application=_metadata(),
        modules=modules or [],
        artifacts=artifacts or [],
        template_provenance=TemplateProvenance(
            template_code=template_code,
            template_version=template_version,
        ),
        technology_profile_provenance=TechnologyProfileProvenance(
            technology_profile_code=profile_code,
            technology_profile_version=profile_version,
        ),
    )


def _artifact(
    code: str = "readme",
    path: str = "README.md",
    artifact_type: str = "DOCUMENTATION",
    module_code: Optional[str] = None,
    language: Optional[str] = None,
    purpose: Optional[str] = None,
    description: Optional[str] = None,
) -> ArtifactSpecification:
    return ArtifactSpecification(
        code=code,
        path=path,
        artifact_type=artifact_type,
        module_code=module_code,
        language=language,
        purpose=purpose,
        description=description,
    )


# =====================================================================
# Canonical Template Configuration
# =====================================================================

TEMPLATE_CONFIG_MINIMAL: Dict[str, Any] = {
    "renderer": "text-template-v1",
    "artifacts": {
        "readme": {
            "template": "# {{ application.name }}\n\n{{ application.description }}\n",
        },
    },
}

TEMPLATE_CONFIG_FULL: Dict[str, Any] = {
    "renderer": "text-template-v1",
    "context": {
        "author": "DisasterForge",
        "license": "MIT",
    },
    "artifacts": {
        "readme": {
            "template": (
                "# {{ application.name }}\n\n"
                "{{ application.description }}\n\n"
                "Version: {{ application.version }}\n"
                "Code: {{ application.code }}\n"
                "Template: {{ template.code }} v{{ template.version }}\n"
                "Profile: {{ technology_profile.code }} v{{ technology_profile.version }}\n"
                "Author: {{ context.author }}\n"
                "License: {{ context.license }}\n"
            ),
        },
        "app_entry": {
            "template": (
                '"""{{ artifact.description }}"""\n\n'
                "APP_NAME = \"{{ application.name }}\"\n"
                "APP_CODE = \"{{ application.code }}\"\n"
            ),
        },
        "config": {
            "template": (
                "# Configuration for {{ application.name }}\n"
                "# Language: {{ artifact.language }}\n"
                "# Module: {{ artifact.module_code }}\n"
            ),
        },
    },
}

TEMPLATE_CONFIG_UNICODE: Dict[str, Any] = {
    "renderer": "text-template-v1",
    "artifacts": {
        "readme": {
            "template": "# {{ application.name }}\n\nÜnïcödé: café, naïve, 日本語\n",
        },
    },
}

TEMPLATE_CONFIG_STATIC: Dict[str, Any] = {
    "renderer": "text-template-v1",
    "artifacts": {
        "readme": {
            "template": "This is static text with no placeholders.\n",
        },
    },
}

TEMPLATE_CONFIG_MULTILINE: Dict[str, Any] = {
    "renderer": "text-template-v1",
    "artifacts": {
        "readme": {
            "template": (
                "Line 1: {{ application.name }}\n"
                "Line 2: {{ application.description }}\n"
                "Line 3: {{ application.code }}\n"
                "Line 4: {{ application.version }}\n"
            ),
        },
    },
}

# Invalid configurations for validation tests

INVALID_CONFIG_NOT_DICT = "not a dict"

INVALID_CONFIG_NO_RENDERER: Dict[str, Any] = {
    "artifacts": {"a": {"template": "hello"}},
}

INVALID_CONFIG_UNSUPPORTED_RENDERER: Dict[str, Any] = {
    "renderer": "jinja2-v1",
    "artifacts": {"a": {"template": "hello"}},
}

INVALID_CONFIG_NO_ARTIFACTS: Dict[str, Any] = {
    "renderer": "text-template-v1",
}

INVALID_CONFIG_EMPTY_ARTIFACTS: Dict[str, Any] = {
    "renderer": "text-template-v1",
    "artifacts": {},
}

INVALID_CONFIG_ARTIFACT_NO_TEMPLATE: Dict[str, Any] = {
    "renderer": "text-template-v1",
    "artifacts": {"a": {}},
}

INVALID_CONFIG_ARTIFACT_EMPTY_TEMPLATE: Dict[str, Any] = {
    "renderer": "text-template-v1",
    "artifacts": {"a": {"template": ""}},
}

INVALID_CONFIG_SECRET_KEY: Dict[str, Any] = {
    "renderer": "text-template-v1",
    "context": {"api_key": "secret-value"},
    "artifacts": {"a": {"template": "hello"}},
}

INVALID_CONFIG_FORBIDDEN_PATTERN_EXEC: Dict[str, Any] = {
    "renderer": "text-template-v1",
    "artifacts": {"a": {"template": "{{ exec('rm -rf /') }}"}},
}

INVALID_CONFIG_FORBIDDEN_PATTERN_IMPORT: Dict[str, Any] = {
    "renderer": "text-template-v1",
    "artifacts": {"a": {"template": "import os\n{{ application.name }}"}},
}
