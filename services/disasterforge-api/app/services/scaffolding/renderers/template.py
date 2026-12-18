"""
Sprint 5.5B — Template-driven artifact renderer.

Provides ``TemplateArtifactRenderer``, a concrete ``ArtifactRenderer``
implementation that resolves declarative template bodies through a safe,
deterministic placeholder-substitution mechanism.

Placeholder syntax: ``{{ namespace.key }}``

Supported namespaces (derived from the ``GenerationSpecification``):
  - ``application``  — name, description, code, version
  - ``template``     — code, version
  - ``technology_profile`` — code, version
  - ``artifact``     — code, path, artifact_type, language, module_code,
                       purpose, description
  - ``context``      — user-defined key/value pairs from template config

The renderer:
  - is deterministic (identical input always yields identical output)
  - is framework- and disaster-domain-neutral
  - performs NO filesystem, network, subprocess, eval, exec, or LLM calls
  - never exposes secrets, environment variables, or runtime state
  - operates only on plain serializable data
"""
from __future__ import annotations

import re
from typing import Any, Dict, FrozenSet, Optional, Set

from app.schemas.generation_specification import (
    ArtifactSpecification,
    GenerationSpecification,
)
from app.services.scaffolding.errors import (
    TemplateConfigurationError,
    TemplateNotFoundError,
    TemplateRenderingError,
    TemplateVariableError,
    UnsafeTemplateError,
    UnsupportedTemplateSyntaxError,
)


# =====================================================================
# Constants
# =====================================================================

_RENDERER_VERSION = "text-template-v1"

# Placeholder pattern: {{ namespace.key }} or {{ namespace.sub.key }}
_PLACEHOLDER_RE = re.compile(
    r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_.]*?)\s*\}\}"
)

# Forbidden patterns in template bodies — must not appear as substrings
# in raw template text (before substitution).
_FORBIDDEN_PATTERNS: FrozenSet[str] = frozenset({
    "__import__",
    "import ",
    "exec(",
    "eval(",
    "compile(",
    "open(",
    "os.system",
    "os.popen",
    "subprocess",
    "socket",
    "requests.",
    "httpx.",
    "urllib.",
    "http.client",
    "getattr(",
    "setattr(",
    "delattr(",
    "__builtins__",
    "__class__",
    "__subclasses__",
    "globals(",
    "locals(",
    "vars(",
})

# Allowed top-level namespaces in the render context.
_ALLOWED_NAMESPACES: FrozenSet[str] = frozenset({
    "application",
    "template",
    "technology_profile",
    "artifact",
    "context",
})

# Secret-like keys that must never appear as context values.
_SECRET_KEY_HINTS: FrozenSet[str] = frozenset({
    "api_key", "apikey", "api_secret",
    "secret", "secrets",
    "password", "passwd", "passphrase",
    "token", "access_token", "refresh_token", "auth_token",
    "credential", "credentials",
    "private_key", "privatekey",
    "secret_key", "secretkey",
})

# Fixed application-metadata keys.
_APPLICATION_KEYS: FrozenSet[str] = frozenset({
    "name", "description", "code", "version",
})

# Fixed template-provenance keys.
_TEMPLATE_KEYS: FrozenSet[str] = frozenset({
    "code", "version",
})

# Fixed technology-profile-provenance keys.
_TECHNOLOGY_PROFILE_KEYS: FrozenSet[str] = frozenset({
    "code", "version",
})

# Fixed artifact-metadata keys.
_ARTIFACT_KEYS: FrozenSet[str] = frozenset({
    "code", "path", "artifact_type", "language",
    "module_code", "purpose", "description",
})

# Maximum template body length (sanity bound).
_MAX_TEMPLATE_BODY_LENGTH = 1_000_000

# Maximum number of placeholders per template (sanity bound).
_MAX_PLACEHOLDERS = 10_000


# =====================================================================
# Template Configuration Schema
# =====================================================================

class TemplateConfiguration:
    """
    Validated, inert, JSON-serializable template configuration.

    This is a plain-Python validated structure (no Pydantic dependency in
    this module) that represents the declarative template contract:

    .. code-block:: json

        {
            "renderer": "text-template-v1",
            "context": { "custom_key": "custom_value" },
            "artifacts": {
                "artifact_code": {
                    "template": "Body with {{ application.name }}"
                }
            }
        }

    Validation is deterministic: identical input always produces the same
    validation result.
    """

    __slots__ = ("_renderer", "_context", "_artifacts")

    def __init__(
        self,
        renderer: str,
        context: Optional[Dict[str, str]],
        artifacts: Dict[str, Dict[str, str]],
    ) -> None:
        self._renderer = renderer
        self._context = dict(context) if context else {}
        self._artifacts = dict(artifacts)

    @property
    def renderer(self) -> str:
        return self._renderer

    @property
    def context(self) -> Dict[str, str]:
        return dict(self._context)

    @property
    def artifacts(self) -> Dict[str, Dict[str, str]]:
        return dict(self._artifacts)

    def get_template_body(self, artifact_code: str) -> Optional[str]:
        """Return the template body for ``artifact_code``, or ``None``."""
        entry = self._artifacts.get(artifact_code)
        if entry is None:
            return None
        return entry.get("template")

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TemplateConfiguration":
        """
        Validate and construct from a plain dict.

        Raises ``TemplateConfigurationError`` on any structural or content
        violation.
        """
        if not isinstance(data, dict):
            raise TemplateConfigurationError(
                "Template configuration must be a JSON object (dict)."
            )

        renderer = data.get("renderer")
        if not isinstance(renderer, str) or not renderer.strip():
            raise TemplateConfigurationError(
                "Template configuration must include a non-empty 'renderer' string."
            )
        if renderer != _RENDERER_VERSION:
            raise TemplateConfigurationError(
                f"Unsupported renderer version '{renderer}'. "
                f"Supported: '{_RENDERER_VERSION}'."
            )

        raw_context = data.get("context")
        context: Dict[str, str] = {}
        if raw_context is not None:
            if not isinstance(raw_context, dict):
                raise TemplateConfigurationError(
                    "Template 'context' must be a JSON object (dict)."
                )
            for key, value in raw_context.items():
                if not isinstance(key, str) or not key.strip():
                    raise TemplateConfigurationError(
                        "Template context keys must be non-empty strings."
                    )
                if not isinstance(value, str):
                    raise TemplateConfigurationError(
                        f"Template context value for '{key}' must be a string."
                    )
                _reject_secret_key(key)
                context[key] = value

        raw_artifacts = data.get("artifacts")
        if not isinstance(raw_artifacts, dict) or not raw_artifacts:
            raise TemplateConfigurationError(
                "Template configuration must include a non-empty 'artifacts' dict."
            )

        artifacts: Dict[str, Dict[str, str]] = {}
        for art_code, art_def in raw_artifacts.items():
            if not isinstance(art_code, str) or not art_code.strip():
                raise TemplateConfigurationError(
                    "Artifact template keys must be non-empty strings."
                )
            if not isinstance(art_def, dict):
                raise TemplateConfigurationError(
                    f"Artifact template definition for '{art_code}' must be a dict."
                )
            body = art_def.get("template")
            if not isinstance(body, str) or not body.strip():
                raise TemplateConfigurationError(
                    f"Artifact template '{art_code}' must include a non-empty "
                    "'template' string."
                )
            if len(body) > _MAX_TEMPLATE_BODY_LENGTH:
                raise TemplateConfigurationError(
                    f"Template body for '{art_code}' exceeds maximum length."
                )
            _reject_forbidden_patterns(body, art_code)
            artifacts[art_code] = {"template": body}

        return cls(renderer=renderer, context=context, artifacts=artifacts)


# =====================================================================
# Render context builder
# =====================================================================

def _build_render_context(
    specification: GenerationSpecification,
    artifact: ArtifactSpecification,
    template_config: TemplateConfiguration,
) -> Dict[str, str]:
    """
    Build an immutable, flat, string-valued render context.

    The context is deterministic and secret-free. It is rebuilt for each
    artifact render call to ensure no cross-artifact contamination.
    """
    ctx: Dict[str, str] = {}

    # Application metadata
    app = specification.application
    ctx["application.name"] = app.name
    ctx["application.description"] = app.description
    ctx["application.code"] = app.code
    ctx["application.version"] = app.version

    # Template provenance
    tp = specification.template_provenance
    if tp is not None:
        ctx["template.code"] = tp.template_code
        ctx["template.version"] = tp.template_version

    # Technology profile provenance
    tpp = specification.technology_profile_provenance
    if tpp is not None:
        ctx["technology_profile.code"] = tpp.technology_profile_code
        ctx["technology_profile.version"] = tpp.technology_profile_version

    # Artifact metadata
    ctx["artifact.code"] = artifact.code
    ctx["artifact.path"] = artifact.path
    ctx["artifact.artifact_type"] = artifact.artifact_type
    if artifact.language is not None:
        ctx["artifact.language"] = artifact.language
    if artifact.module_code is not None:
        ctx["artifact.module_code"] = artifact.module_code
    if artifact.purpose is not None:
        ctx["artifact.purpose"] = artifact.purpose
    if artifact.description is not None:
        ctx["artifact.description"] = artifact.description

    # Custom context from template configuration
    for key, value in template_config.context.items():
        ctx[f"context.{key}"] = value

    return ctx


# =====================================================================
# Placeholder resolver
# =====================================================================

def _resolve_placeholders(
    template_body: str,
    context: Dict[str, str],
    artifact_code: str,
) -> str:
    """
    Resolve all ``{{ key }}`` placeholders in ``template_body``.

    Raises ``TemplateVariableError`` if a placeholder references a key not
    present in ``context``.

    Returns the fully-resolved string with no remaining supported
    placeholder tokens.
    """
    unresolved: list[str] = []

    def _replacer(match: re.Match) -> str:
        key = match.group(1)
        value = context.get(key)
        if value is None:
            unresolved.append(key)
            return match.group(0)  # keep original for error reporting
        return value

    result = _PLACEHOLDER_RE.sub(_replacer, template_body)

    if unresolved:
        keys_sample = ", ".join(repr(k) for k in unresolved[:5])
        raise TemplateVariableError(
            f"Artifact '{artifact_code}' template references undefined "
            f"variable(s): {keys_sample}"
        )

    return result


def _has_unresolved_placeholders(text: str) -> bool:
    """Check whether ``text`` contains any remaining ``{{ ... }}`` tokens."""
    return bool(_PLACEHOLDER_RE.search(text))


# =====================================================================
# Safety validators
# =====================================================================

def _reject_forbidden_patterns(body: str, artifact_code: str) -> None:
    """Reject template bodies containing dangerous substrings."""
    body_lower = body.lower()
    for pattern in _FORBIDDEN_PATTERNS:
        if pattern.lower() in body_lower:
            raise UnsafeTemplateError(
                f"Artifact template '{artifact_code}' contains a disallowed "
                f"construct: '{pattern}'. Templates must be inert text only."
            )


def _reject_secret_key(key: str) -> None:
    """Reject context keys that look secret-like."""
    normalized = key.strip().lower().replace("-", "_")
    if normalized in _SECRET_KEY_HINTS:
        raise UnsafeTemplateError(
            f"Context key '{key}' resembles a secret and is not allowed "
            "in template configuration."
        )


# =====================================================================
# TemplateArtifactRenderer
# =====================================================================

class TemplateArtifactRenderer:
    """
    Deterministic, declarative, template-driven ``ArtifactRenderer``.

    Resolves ``{{ namespace.key }}`` placeholders against an explicit render
    context derived from the ``GenerationSpecification`` and template
    configuration.

    The renderer is filesystem-independent, framework-agnostic, and
    disaster-domain-neutral. It performs no execution, no I/O, and no
    mutation of the specification.

    Usage::

        renderer = TemplateArtifactRenderer(
            specification=spec,
            template_config=TemplateConfiguration.from_dict(config),
        )
        engine = ScaffoldingEngine(renderer=renderer)
        result = engine.scaffold(spec, workspace_root)
    """

    def __init__(
        self,
        specification: GenerationSpecification,
        template_config: TemplateConfiguration,
        profile_config: Optional[Dict[str, Any]] = None,
    ) -> None:
        if not isinstance(specification, GenerationSpecification):
            raise TemplateConfigurationError(
                "TemplateArtifactRenderer requires a GenerationSpecification."
            )
        if not isinstance(template_config, TemplateConfiguration):
            raise TemplateConfigurationError(
                "TemplateArtifactRenderer requires a TemplateConfiguration."
            )
        self._specification = specification
        self._template_config = template_config
        self._profile_config: Dict[str, Any] = {}
        if profile_config is not None:
            if not isinstance(profile_config, dict):
                raise TemplateConfigurationError(
                    "Profile configuration must be a dict."
                )
            self._profile_config = dict(profile_config)

    @property
    def specification(self) -> GenerationSpecification:
        return self._specification

    @property
    def template_config(self) -> TemplateConfiguration:
        return self._template_config

    def render(self, artifact: ArtifactSpecification) -> str:
        """Render the artifact content by resolving template placeholders."""
        body = self._template_config.get_template_body(artifact.code)
        if body is None:
            raise TemplateNotFoundError(
                f"No template definition found for artifact '{artifact.code}'. "
                f"Available template artifacts: "
                f"{sorted(self._template_config.artifacts.keys())}."
            )

        context = _build_render_context(
            self._specification, artifact, self._template_config
        )

        rendered = _resolve_placeholders(body, context, artifact.code)

        if _has_unresolved_placeholders(rendered):
            raise UnsupportedTemplateSyntaxError(
                f"Artifact '{artifact.code}' template contains unresolved "
                "placeholder tokens after rendering."
            )

        return rendered
