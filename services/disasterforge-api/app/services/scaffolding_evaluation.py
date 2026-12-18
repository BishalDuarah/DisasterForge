"""
Sprint 5.5F — Pure Scaffolding Evaluation (non-persisted).

Provides a deterministic ``ScaffoldingEvaluator`` that computes an
immutable ``ScaffoldingEvaluationResult`` from a validated
``GenerationSpecification`` and the deterministic output of the
scaffolding engine.

This module is purely computational:

  * It NEVER mutates the specification or any database record.
  * It NEVER touches the filesystem.
  * It NEVER calls the LLM, network, or package manager.
  * It is fully deterministic: identical input always produces the
    same result.

Evaluation fields:

  * ``artifact_count`` — materialized non-manifest files
  * ``module_count`` — spec-level declared modules
  * ``manifest_count`` — manifest files materialized
  * ``external_dependency_count`` — spec-level external dependencies
  * ``requirement_traceability_coverage`` — fraction of spec-level
    requirement codes covered by module/artifact traceability
  * ``architecture_traceability_coverage`` — fraction of spec-level
    architecture codes (components + APIs + entities) covered
  * ``task_traceability_coverage`` — fraction of spec-level task codes
    covered
  * ``reproducible`` — whether two file sets are byte-identical
  * ``generation_latency_ms`` / ``scaffolding_latency_ms`` — diagnostics only
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet, Optional, Sequence, Set, Tuple

from app.schemas.generation_specification import GenerationSpecification
from app.services.scaffolding.filesystem import GeneratedFile


# =====================================================================
# Normalization helpers
# =====================================================================

def _logical_path(path: str) -> str:
    """Normalize a workspace-relative path for comparison."""
    return path.replace("\\", "/").rstrip("/")


def _set_from_codes(*lists: Optional[list]) -> FrozenSet[str]:
    """Flatten optional code lists into a single frozenset."""
    result: Set[str] = set()
    for codes in lists:
        if codes:
            result.update(codes)
    return frozenset(result)


# =====================================================================
# ScaffoldingEvaluationResult
# =====================================================================

@dataclass(frozen=True)
class ScaffoldingEvaluationResult:
    """
    Immutable, deterministic evaluation result.

    Only pure, reproducible information is included. Latency fields
    are informational diagnostics only and must not be asserted with
    brittle exactness.
    """
    success: bool
    artifact_count: int
    module_count: int
    manifest_count: int
    external_dependency_count: int
    requirement_traceability_coverage: float
    architecture_traceability_coverage: float
    task_traceability_coverage: float
    reproducible: bool
    generation_latency_ms: Optional[int]
    scaffolding_latency_ms: Optional[int]

    def as_dict(self) -> dict:
        return {
            "success": self.success,
            "artifact_count": self.artifact_count,
            "module_count": self.module_count,
            "manifest_count": self.manifest_count,
            "external_dependency_count": self.external_dependency_count,
            "requirement_traceability_coverage": self.requirement_traceability_coverage,
            "architecture_traceability_coverage": self.architecture_traceability_coverage,
            "task_traceability_coverage": self.task_traceability_coverage,
            "reproducible": self.reproducible,
            "generation_latency_ms": self.generation_latency_ms,
            "scaffolding_latency_ms": self.scaffolding_latency_ms,
        }


# =====================================================================
# ScaffoldingEvaluator
# =====================================================================

class ScaffoldingEvaluator:
    """
    Pure, deterministic evaluation of a scaffolding outcome.

    Coverage metrics are derived exclusively from fields present in the
    ``GenerationSpecification``.

    Requirement coverage:
        universe  = spec.traceability.requirement_codes
        covered   = requirement_codes referenced by any module or artifact
        coverage  = |intersection| / |universe| (1.0 when universe is empty)

    Architecture coverage:
        universe  = architecture_component_codes + architecture_api_codes
                   + architecture_data_entity_codes from spec.traceability
        covered   = union of architecture code families from modules + artifacts
        coverage  = |intersection| / |universe| (1.0 when universe is empty)

    Task coverage:
        universe  = spec.traceability.task_codes
                   + spec.project_plan_provenance.task_codes
        covered   = task_codes referenced by modules + artifacts
        coverage  = |intersection| / |universe| (1.0 when universe is empty)
    """

    @staticmethod
    def reproducibility_fingerprint(
        files: Sequence[GeneratedFile],
    ) -> Tuple[Tuple[str, int, str], ...]:
        """
        Deterministic, ordering-stable fingerprint for reproducibility checks.

        Returns a sorted tuple of ``(path, size, content_hash)`` tuples.
        """
        return tuple(sorted((f.path, f.size, f.content_hash) for f in files))

    @staticmethod
    def are_reproducible(
        first: Sequence[GeneratedFile],
        second: Sequence[GeneratedFile],
    ) -> bool:
        """True when two file sets have identical fingerprint."""
        return (
            ScaffoldingEvaluator.reproducibility_fingerprint(first)
            == ScaffoldingEvaluator.reproducibility_fingerprint(second)
        )

    @staticmethod
    def requirement_traceability_coverage(
        spec: GenerationSpecification,
    ) -> float:
        """Fraction of spec-level requirement codes covered by module/artifact traceability."""
        trace = spec.traceability
        if trace is None or not trace.requirement_codes:
            return 1.0

        universe = set(trace.requirement_codes)
        covered: Set[str] = set()
        for module in spec.modules:
            if module.traceability and module.traceability.requirement_codes:
                covered.update(module.traceability.requirement_codes)
        for artifact in spec.artifacts:
            if artifact.traceability and artifact.traceability.requirement_codes:
                covered.update(artifact.traceability.requirement_codes)

        if not universe:
            return 1.0
        return len(covered & universe) / len(universe)

    @staticmethod
    def architecture_traceability_coverage(
        spec: GenerationSpecification,
    ) -> float:
        """Fraction of spec-level architecture codes covered by module/artifact traceability."""
        trace = spec.traceability
        if trace is None:
            return 1.0

        universe = _set_from_codes(
            trace.architecture_component_codes,
            trace.architecture_api_codes,
            trace.architecture_data_entity_codes,
        )
        if not universe:
            return 1.0

        covered: Set[str] = set()
        for entity in [*spec.modules, *spec.artifacts]:
            t = entity.traceability
            if t is None:
                continue
            covered.update(t.architecture_component_codes or [])
            covered.update(t.architecture_api_codes or [])
            covered.update(t.architecture_data_entity_codes or [])

        return len(covered & universe) / len(universe)

    @staticmethod
    def task_traceability_coverage(
        spec: GenerationSpecification,
    ) -> float:
        """Fraction of spec-level task codes covered by module/artifact traceability."""
        trace = spec.traceability
        plan_prov = spec.project_plan_provenance

        universe: Set[str] = set()
        if trace and trace.task_codes:
            universe.update(trace.task_codes)
        if plan_prov and plan_prov.task_codes:
            universe.update(plan_prov.task_codes)

        if not universe:
            return 1.0

        covered: Set[str] = set()
        for entity in [*spec.modules, *spec.artifacts]:
            t = entity.traceability
            if t is not None and t.task_codes:
                covered.update(t.task_codes)

        return len(covered & universe) / len(universe)

    def evaluate(
        self,
        *,
        specification: GenerationSpecification,
        files: Sequence[GeneratedFile],
        reproducible: bool = True,
        manifest_paths: Sequence[str] = (),
        generation_latency_ms: Optional[int] = None,
        scaffolding_latency_ms: Optional[int] = None,
    ) -> ScaffoldingEvaluationResult:
        """
        Compute a deterministic evaluation result.

        ``manifest_paths`` is the workspace-relative path(s) declared as
        manifest destinations by the TechnologyProfile configuration.
        Files whose normalized path matches one of these paths are counted
        as manifest files; the remainder are counted as artifact files.

        ``success`` is True when:
          1. every declared spec artifact path appears among the materialized
             files (excluding manifest paths), AND
          2. every manifest path appears among the materialized files.
        """
        manifest_path_set = {_logical_path(p) for p in manifest_paths}
        all_file_paths = {_logical_path(f.path) for f in files}

        manifest_count = len(manifest_path_set & all_file_paths)
        artifact_count = max(0, len(files) - manifest_count)

        expected_artifact_paths = {
            _logical_path(a.path) for a in specification.artifacts
        }

        all_manifests_present = manifest_path_set <= all_file_paths
        all_artifacts_present = expected_artifact_paths <= (
            all_file_paths - manifest_path_set
        )

        success = all_manifests_present and all_artifacts_present and artifact_count >= 1

        return ScaffoldingEvaluationResult(
            success=success,
            artifact_count=artifact_count,
            module_count=len(specification.modules),
            manifest_count=manifest_count,
            external_dependency_count=len(
                specification.external_dependencies or []
            ),
            requirement_traceability_coverage=(
                self.requirement_traceability_coverage(specification)
            ),
            architecture_traceability_coverage=(
                self.architecture_traceability_coverage(specification)
            ),
            task_traceability_coverage=(
                self.task_traceability_coverage(specification)
            ),
            reproducible=reproducible,
            generation_latency_ms=generation_latency_ms,
            scaffolding_latency_ms=scaffolding_latency_ms,
        )


# =====================================================================
# Module-level convenience
# =====================================================================

scaffolding_evaluator = ScaffoldingEvaluator()
