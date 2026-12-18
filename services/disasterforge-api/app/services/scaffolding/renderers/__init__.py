"""
Sprint 5.5B — Template-driven artifact renderers.

Provides concrete ``ArtifactRenderer`` implementations that map artifact
specifications to inert UTF-8 text through declarative template
configuration. This package is framework- and disaster-domain-neutral.

All renderers:
  - operate only on plain serializable data
  - perform no filesystem, network, subprocess, or LLM calls
  - produce deterministic output for identical input
"""
from app.services.scaffolding.renderers.template import (
    TemplateArtifactRenderer,
    TemplateConfiguration,
)

__all__ = [
    "TemplateArtifactRenderer",
    "TemplateConfiguration",
]
