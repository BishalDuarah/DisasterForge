"""
Sprint 5.3C — Deterministic Generation Specification Fixtures.

Provides reusable canonical input and output fixtures for testing the
GenerationSpecification pipeline. All fixtures are:

  - Deterministic (no random values, timestamps, UUIDs)
  - Valid against the 5.3A contract and 5.3B agent expectations
  - Generic (no domain-specific naming)
  - Stable across repeated invocations
"""
from typing import Any, Dict

from ai_engine.agents.generation import (
    ArchitectureApiSnapshot,
    ArchitectureComponentSnapshot,
    ArchitectureDataEntitySnapshot,
    ArchitectureDecisionSnapshot,
    ArchitectureRelationshipSnapshot,
    ArchitectureSnapshot,
    GenerationSpecificationInput,
    PlanDependencySnapshot,
    PlanEpicSnapshot,
    PlanMilestoneSnapshot,
    PlanRequirementMappingSnapshot,
    PlanTaskSnapshot,
    PlanArchitectureMappingSnapshot,
    ProjectContextSnapshot,
    ProjectPlanSnapshot,
    RequirementSnapshot,
    TechnologyProfileSnapshot,
    TemplateSnapshot,
)

# =====================================================================
# Canonical Input Fixture — GenerationSpecificationInput
# =====================================================================

SPECIFICATION_INPUT = GenerationSpecificationInput(
    project=ProjectContextSnapshot(
        project_id="proj-sample-001",
        project_name="Sample Generic Application",
        project_description="A generic sample application used for deterministic testing.",
        disaster_type="generic",
    ),
    requirements=[
        RequirementSnapshot(
            id="req-001",
            requirement_code="FR-001",
            title="Requirement Submission",
            description="Users can submit requirements through the application.",
            requirement_type="FUNCTIONAL",
            priority="CRITICAL",
        ),
        RequirementSnapshot(
            id="req-002",
            requirement_code="FR-002",
            title="Requirement Validation",
            description="System validates submitted requirements automatically.",
            requirement_type="FUNCTIONAL",
            priority="HIGH",
        ),
        RequirementSnapshot(
            id="req-003",
            requirement_code="FR-003",
            title="Resource Tracking",
            description="System tracks and reports resource allocation status.",
            requirement_type="FUNCTIONAL",
            priority="HIGH",
        ),
        RequirementSnapshot(
            id="req-004",
            requirement_code="NFR-001",
            title="Response Time",
            description="API responses must be under 200ms for 95th percentile.",
            requirement_type="NON_FUNCTIONAL",
            priority="HIGH",
        ),
    ],
    architecture=ArchitectureSnapshot(
        architecture_id="arch-sample-001",
        version=1,
        architecture_style="MODULAR_MONOLITH",
        title="Sample Application Architecture",
        description="Modular monolith with a processing layer and a persistence layer.",
        components=[
            ArchitectureComponentSnapshot(
                component_code="CMP-001",
                name="Processing Layer",
                component_type="BACKEND",
                description="Handles core business logic for requirement processing.",
                responsibilities=["Processing", "Validation", "Orchestration"],
                technology="python",
            ),
            ArchitectureComponentSnapshot(
                component_code="CMP-002",
                name="Persistence Layer",
                component_type="SERVICE",
                description="Handles data storage and retrieval operations.",
                responsibilities=["Storage", "Retrieval"],
                technology="python",
            ),
        ],
        component_relationships=[
            ArchitectureRelationshipSnapshot(
                source_component_code="CMP-001",
                target_component_code="CMP-002",
                relationship_type="CALLS",
                description="Processing layer delegates data operations to persistence layer.",
            ),
        ],
        data_entities=[
            ArchitectureDataEntitySnapshot(
                entity_code="ENT-001",
                name="Requirement",
                description="A submitted requirement record.",
                attributes={"id": "UUID", "title": "STRING", "status": "STRING"},
            ),
            ArchitectureDataEntitySnapshot(
                entity_code="ENT-002",
                name="ValidationResult",
                description="Result of a validation check on a requirement.",
                attributes={"id": "UUID", "requirement_id": "UUID", "passed": "BOOLEAN"},
            ),
        ],
        apis=[
            ArchitectureApiSnapshot(
                api_code="API-001",
                name="Submit Requirement",
                method="POST",
                path="/api/v1/requirements",
                description="Creates a new requirement.",
                authentication_required=False,
            ),
            ArchitectureApiSnapshot(
                api_code="API-002",
                name="Validate Requirement",
                method="POST",
                path="/api/v1/requirements/validate",
                description="Validates a submitted requirement.",
                authentication_required=False,
            ),
        ],
        architecture_decisions=[
            ArchitectureDecisionSnapshot(
                decision_code="ADR-001",
                title="Modular monolith approach",
                context="Small team needs rapid iteration.",
                decision="Use modular monolith architecture.",
                rationale="Reduces operational complexity.",
                alternatives="Microservices",
                consequences="Simplified deployment and debugging.",
            ),
        ],
    ),
    project_plan=ProjectPlanSnapshot(
        plan_id="plan-sample-001",
        plan_version="1.0",
        title="Sample Application Implementation Plan",
        description="Plan for the sample generic application.",
        milestones=[
            PlanMilestoneSnapshot(
                code="M-001",
                name="Foundation",
                description="Core infrastructure setup.",
                order_index=1,
            ),
            PlanMilestoneSnapshot(
                code="M-002",
                name="Core Features",
                description="Main feature implementation.",
                order_index=2,
            ),
        ],
        epics=[
            PlanEpicSnapshot(
                code="EPIC-001",
                name="Requirements Processing",
                description="Requirement submission and validation.",
                priority="HIGH",
                milestone_code="M-001",
                order_index=1,
            ),
            PlanEpicSnapshot(
                code="EPIC-002",
                name="Data Persistence",
                description="Database and storage implementation.",
                priority="HIGH",
                milestone_code="M-002",
                order_index=2,
            ),
        ],
        tasks=[
            PlanTaskSnapshot(
                code="TASK-001",
                title="Requirement submission endpoint",
                description="Implement POST /api/v1/requirements endpoint.",
                task_type="API",
                priority="CRITICAL",
                epic_code="EPIC-001",
                parent_task_code=None,
                estimated_effort=8.0,
                effort_unit="HOURS",
                order_index=1,
            ),
            PlanTaskSnapshot(
                code="TASK-002",
                title="Requirement validation service",
                description="Implement validation business logic.",
                task_type="BACKEND",
                priority="HIGH",
                epic_code="EPIC-001",
                parent_task_code=None,
                estimated_effort=12.0,
                effort_unit="HOURS",
                order_index=2,
            ),
            PlanTaskSnapshot(
                code="TASK-003",
                title="Requirement model definition",
                description="Define requirement and validation-result data models.",
                task_type="DATABASE",
                priority="HIGH",
                epic_code="EPIC-002",
                parent_task_code=None,
                estimated_effort=6.0,
                effort_unit="HOURS",
                order_index=3,
            ),
        ],
        dependencies=[
            PlanDependencySnapshot(
                predecessor_task_code="TASK-001",
                successor_task_code="TASK-002",
                dependency_type="BLOCKS",
                description="Endpoint must exist before validation service can be wired.",
            ),
        ],
        requirement_mappings=[
            PlanRequirementMappingSnapshot(
                requirement_code="FR-001",
                milestone_codes=["M-001"],
                epic_codes=["EPIC-001"],
                task_codes=["TASK-001", "TASK-003"],
            ),
            PlanRequirementMappingSnapshot(
                requirement_code="FR-002",
                milestone_codes=["M-001", "M-002"],
                epic_codes=["EPIC-001", "EPIC-002"],
                task_codes=["TASK-002"],
            ),
            PlanRequirementMappingSnapshot(
                requirement_code="FR-003",
                milestone_codes=["M-002"],
                epic_codes=["EPIC-002"],
                task_codes=["TASK-003"],
            ),
        ],
        architecture_mappings=[
            PlanArchitectureMappingSnapshot(
                task_code="TASK-001",
                component_codes=["CMP-001"],
                api_codes=["API-001"],
                data_entity_codes=["ENT-001"],
            ),
            PlanArchitectureMappingSnapshot(
                task_code="TASK-002",
                component_codes=["CMP-001"],
                api_codes=["API-002"],
                data_entity_codes=["ENT-002"],
            ),
        ],
    ),
    template=TemplateSnapshot(
        template_code="generic-backend-app",
        template_version="1.0",
        name="Generic Backend Application",
        description="Standard backend application template for testing.",
        configuration={
            "structure": {"layout": "MODULAR"},
            "sections": ["core", "data"],
        },
    ),
    technology_profile=TechnologyProfileSnapshot(
        technology_profile_code="python-web-stack",
        technology_profile_version="1.0",
        name="Python Web Stack",
        description="Generic Python web technology profile.",
        configuration={
            "backend": {"language": "python", "framework": "generic"},
            "database": {"engine": "generic"},
        },
    ),
    user_request="Generate the sample generic application.",
)

# =====================================================================
# Canonical Output Fixture — GenerationSpecification raw dict
# =====================================================================

SPECIFICATION_OUTPUT: Dict[str, Any] = {
    "schema_version": "1.0",
    "application": {
        "name": "Sample Generic Application",
        "description": "A generic sample application for deterministic testing.",
        "code": "sample-generic-app",
        "version": "1.0",
    },
    "modules": [
        {
            "code": "core",
            "name": "Core Business Logic",
            "description": "Core requirement processing and validation logic.",
            "module_type": "BACKEND",
            "traceability": {
                "requirement_codes": ["FR-001", "FR-002"],
                "architecture_component_codes": ["CMP-001"],
                "architecture_api_codes": ["API-001", "API-002"],
                "task_codes": ["TASK-001", "TASK-002"],
            },
        },
        {
            "code": "data",
            "name": "Data Persistence",
            "description": "Persistence layer for requirements and validation results.",
            "module_type": "SERVICE",
            "traceability": {
                "requirement_codes": ["FR-003"],
                "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
                "task_codes": ["TASK-003"],
            },
        },
    ],
    "artifacts": [
        {
            "code": "app_entry",
            "path": "core/main.py",
            "artifact_type": "SOURCE",
            "description": "Application entry point wiring routes and middleware.",
            "module_code": "core",
            "language": "python",
            "purpose": "Bootstraps the web application.",
            "traceability": {
                "requirement_codes": ["FR-001"],
                "architecture_component_codes": ["CMP-001"],
                "architecture_api_codes": ["API-001"],
                "task_codes": ["TASK-001"],
            },
        },
        {
            "code": "validation_service",
            "path": "core/services/validation.py",
            "artifact_type": "SOURCE",
            "description": "Requirement validation business logic.",
            "module_code": "core",
            "language": "python",
            "purpose": "Validates and processes requirements.",
            "dependencies": [
                {
                    "source_artifact_code": "validation_service",
                    "target_artifact_code": "validation_model",
                    "dependency_type": "IMPORT",
                    "description": "Service uses the validation data model.",
                },
            ],
            "traceability": {
                "requirement_codes": ["FR-002"],
                "architecture_component_codes": ["CMP-001"],
                "architecture_api_codes": ["API-002"],
                "task_codes": ["TASK-002"],
            },
        },
        {
            "code": "requirement_model",
            "path": "data/models/requirement.py",
            "artifact_type": "DATABASE",
            "description": "Requirement data model definition.",
            "module_code": "data",
            "language": "python",
            "purpose": "Defines the requirement entity structure.",
            "traceability": {
                "requirement_codes": ["FR-001", "FR-003"],
                "architecture_data_entity_codes": ["ENT-001"],
                "task_codes": ["TASK-003"],
            },
        },
        {
            "code": "validation_model",
            "path": "data/models/validation.py",
            "artifact_type": "DATABASE",
            "description": "Validation result data model definition.",
            "module_code": "data",
            "language": "python",
            "purpose": "Defines the validation result entity structure.",
            "traceability": {
                "requirement_codes": ["FR-002"],
                "architecture_data_entity_codes": ["ENT-002"],
                "task_codes": ["TASK-003"],
            },
        },
        {
            "code": "config_settings",
            "path": "core/config/settings.py",
            "artifact_type": "CONFIGURATION",
            "description": "Application configuration settings.",
            "module_code": "core",
            "language": "python",
            "purpose": "Centralizes application configuration.",
        },
        {
            "code": "app_tests",
            "path": "tests/test_core.py",
            "artifact_type": "TEST",
            "description": "Core business logic tests.",
            "module_code": "core",
            "language": "python",
            "purpose": "Validates core requirement processing behavior.",
            "dependencies": [
                {
                    "source_artifact_code": "app_tests",
                    "target_artifact_code": "app_entry",
                    "dependency_type": "IMPORT",
                    "description": "Tests exercise the application entry point.",
                },
            ],
        },
    ],
    "external_dependencies": [
        {
            "name": "fastapi",
            "version_constraint": ">=0.100.0",
            "ecosystem": "pypi",
            "description": "Web framework.",
        },
        {
            "name": "pydantic",
            "version_constraint": ">=2.0",
            "ecosystem": "pypi",
            "description": "Data validation.",
        },
        {
            "name": "sqlalchemy",
            "version_constraint": ">=2.0",
            "ecosystem": "pypi",
            "description": "ORM and database access.",
        },
    ],
    "traceability": {
        "requirement_codes": ["FR-001", "FR-002", "FR-003", "NFR-001"],
        "architecture_component_codes": ["CMP-001", "CMP-002"],
        "architecture_api_codes": ["API-001", "API-002"],
        "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
        "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
    },
    "template_provenance": {
        "template_code": "generic-backend-app",
        "template_version": "1.0",
    },
    "technology_profile_provenance": {
        "technology_profile_code": "python-web-stack",
        "technology_profile_version": "1.0",
    },
    "project_plan_provenance": {
        "project_plan_id": "plan-sample-001",
        "project_plan_version": "1.0",
        "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
    },
    "_metadata": {
        "model_provider": "mock",
        "model_name": "mock-model",
        "latency_ms": 80,
        "input_tokens": 300,
        "output_tokens": 700,
        "total_tokens": 1000,
    },
}

# =====================================================================
# Invalid Output Fixtures — raw provider responses for failure tests
# =====================================================================

INVALID_JSON = "this is not valid json"

INVALID_SCHEMA_MISSING_FIELDS: Dict[str, Any] = {
    "schema_version": "1.0",
}

INVALID_ARTIFACT_REFERENCES_NONEXISTENT_MODULE: Dict[str, Any] = {
    **SPECIFICATION_OUTPUT,
    "artifacts": [
        {
            "code": "orphan_file",
            "path": "orphans/file.py",
            "artifact_type": "SOURCE",
            "description": "An artifact belonging to no module.",
            "module_code": "nonexistent_module",
            "language": "python",
            "purpose": "Tests module reference validation.",
        },
    ],
}

INVALID_DUPLICATE_ARTIFACT_PATH: Dict[str, Any] = {
    **SPECIFICATION_OUTPUT,
    "artifacts": [
        {
            "code": "artifact_alpha",
            "path": "shared/identical.py",
            "artifact_type": "SOURCE",
            "description": "First artifact at the path.",
            "module_code": "core",
            "language": "python",
            "purpose": "First artifact.",
        },
        {
            "code": "artifact_beta",
            "path": "shared/identical.py",
            "artifact_type": "SOURCE",
            "description": "Second artifact at the same path.",
            "module_code": "core",
            "language": "python",
            "purpose": "Second artifact with duplicate path.",
        },
    ],
}

INVALID_CIRCULAR_DEPENDENCY: Dict[str, Any] = {
    **SPECIFICATION_OUTPUT,
    "artifacts": [
        {
            "code": "artifact_a",
            "path": "cycle/a.py",
            "artifact_type": "SOURCE",
            "description": "First artifact in a circular dependency.",
            "module_code": "core",
            "language": "python",
            "purpose": "Part of a cycle.",
            "dependencies": [
                {
                    "source_artifact_code": "artifact_a",
                    "target_artifact_code": "artifact_b",
                    "dependency_type": "IMPORT",
                    "description": "A depends on B.",
                },
            ],
        },
        {
            "code": "artifact_b",
            "path": "cycle/b.py",
            "artifact_type": "SOURCE",
            "description": "Second artifact in a circular dependency.",
            "module_code": "core",
            "language": "python",
            "purpose": "Part of a cycle.",
            "dependencies": [
                {
                    "source_artifact_code": "artifact_b",
                    "target_artifact_code": "artifact_a",
                    "dependency_type": "IMPORT",
                    "description": "B depends on A, completing the cycle.",
                },
            ],
        },
    ],
}

INVALID_FABRICATED_REFERENCE: Dict[str, Any] = {
    **SPECIFICATION_OUTPUT,
    "traceability": {
        "requirement_codes": ["FR-001", "FR-002", "FR-003", "NFR-001", "FR-999"],
        "architecture_component_codes": ["CMP-001", "CMP-002"],
        "architecture_api_codes": ["API-001", "API-002"],
        "architecture_data_entity_codes": ["ENT-001", "ENT-002"],
        "task_codes": ["TASK-001", "TASK-002", "TASK-003"],
    },
}

INVALID_WRONG_TEMPLATE_PROVENANCE: Dict[str, Any] = {
    **SPECIFICATION_OUTPUT,
    "template_provenance": {
        "template_code": "wrong-template-code",
        "template_version": "9.9",
    },
}

INVALID_WRONG_PROFILE_PROVENANCE: Dict[str, Any] = {
    **SPECIFICATION_OUTPUT,
    "technology_profile_provenance": {
        "technology_profile_code": "wrong-profile-code",
        "technology_profile_version": "9.9",
    },
}
