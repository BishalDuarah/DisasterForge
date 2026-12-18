import asyncio
import json
import re
from typing import Any, Dict, List, Optional
from ai_engine.providers.base import LLMProvider


class MockProvider(LLMProvider):
    """
    Deterministic Mock LLM provider used by automated tests to return
    syntactically valid requirements analysis results without making API calls.

    Supports a ``mode`` selection for the ``GenerationSpecification`` branch so
    focused Sprint 5.3C tests can deterministically exercise the provider with
    valid, malformed, schema-invalid, fabricated-reference, and
    wrong-provenance responses. Every response is computed from static data
    (no randomness, time, UUIDs, environment, or network state).

    In ``VALID`` mode the provider models a real LLM answering for the actual
    generation context: it reads the application template, technology profile,
    requirements, architecture, and project-plan snapshots that the
    GenerationSpecificationAgent embedded in the user prompt and derives the
    generated specification's provenance codes, traceability references, and
    project-plan task references from exactly those supplied definitions. This
    keeps the validity of the canonical response tied to the actual generation
    context instead of hardcoded codes. Prompts without the snapshot blocks
    keep the stable legacy defaults, so direct provider calls without a
    generation context remain deterministic. Error modes (``INVALID_JSON``,
    ``INVALID_SCHEMA``, ``WRONG_TEMPLATE``, ``WRONG_PROFILE``, ...) are
    intentionally unchanged; the wrong-provenance and fabricated-reference
    modes still emit deliberately mismatched codes so the agent's output-safety
    validation remains testable.

    Call tracking is exposed for tests via ``call_count`` and the
    ``last_*`` attributes. The ``LLMProvider`` interface is unchanged.

    In refinement mode (prompt contains the ``Existing Source Architecture``
    marker) the provider applies the refinement instruction: expansion requests
    (complete requirement traceability, incident management, emergency alerts,
    status tracking, authorization/access control, SOS submission, dispatch
    coordination, latency/performance) deterministically add missing
    architecture artifacts whose traceability references only the requirement
    codes actually supplied in the prompt; other instructions preserve the
    base architecture in place.

    In project-planning mode (prompt contains the ``Approved Requirements
    Snapshot`` and ``Approved Architecture Snapshot`` markers) the provider
    builds a deterministic plan whose requirement traceability and architecture
    traceability are derived from the exact requirement codes and architecture
    artifact codes supplied in the prompt: every approved requirement is
    represented by at least one implementation/verification task, constraints
    and non-functional requirements get explicit tasks, and every task-to-
    architecture reference points at an artifact that actually exists in the
    supplied architecture snapshot. Prompts without those blocks keep the
    stable legacy plan literal.
    """

    GENERATION_MODES = frozenset({
        "VALID",
        "CANONICAL",
        "INVALID_JSON",
        "INVALID_SCHEMA",
        "INVALID_ARTIFACT_REFERENCE",
        "DUPLICATE_ARTIFACT_PATH",
        "CIRCULAR_DEPENDENCY",
        "FABRICATED_REFERENCE",
        "WRONG_TEMPLATE",
        "WRONG_PROFILE",
    })

    # Deterministic architecture-refinement vocabulary. Fixed iteration order
    # keeps new artifact codes stable across repeated calls with identical
    # input, regardless of Python's set ordering.
    _ARCH_REFINEMENT_TOPIC_ORDER = (
        "incident_management",
        "emergency_alerts",
        "status_tracking",
        "authorization_access",
        "sos_submission",
        "dispatch_coordination",
        "latency_performance",
        "data_storage",
    )

    # Keyword groups used to classify approved requirements and the refinement
    # instruction (matched against title/description/instruction text).
    _TOPIC_KEYWORDS = {
        "incident_management": ("incident", "emergency"),
        "emergency_alerts": ("alert", "alarm", "notif", "broadcast", "warning"),
        "status_tracking": ("status", "lifecycle", "dashboard", "active", "real-time", "real time"),
        "authorization_access": ("authoriz", "permission", "access control", "rbac", "role-base", "authentication"),
        "sos_submission": ("sos", "distress", "geolocation", "coordinates"),
        "dispatch_coordination": ("dispatch", "coordinat", "agency"),
        "latency_performance": ("latency", "performance", "throughput", "millisecond", "second"),
        "data_storage": ("storage", "postgres", "persisten", "sql", "table"),
    }

    # Name-level markers used to decide whether an existing base artifact of a
    # given kind already represents a topic (so the refinement only adds what is
    # genuinely missing). Matched against component/data-entity/API names and
    # architectural-decision titles.
    _TOPIC_NAME_MARKERS = {
        "incident_management": ("incident", "emergency"),
        "emergency_alerts": ("alert", "notif"),
        "status_tracking": ("status", "tracker"),
        "authorization_access": ("authoriz", "permission", "access control", "auth"),
        "sos_submission": ("sos", "distress"),
        "dispatch_coordination": ("dispatch", "coordinat"),
        "latency_performance": ("latency", "performance"),
        "data_storage": ("storage", "postgres", "database"),
    }

    # Additional instruction-level triggers for "expand / complete traceability"
    # requests that do not necessarily carry a domain-topic keyword themselves.
    _EXPANSION_INSTRUCTION_TERMS = (
        "traceab",
        "coverage",
        "complet",
        "expand",
        "requirement mapping",
        "all approved",
        "add missing",
    )

    _CATALOG_KINDS = ("components", "data_entities", "apis", "architecture_decisions")

    _KIND_CODES = {
        "components": "component_code",
        "data_entities": "entity_code",
        "apis": "api_code",
        "architecture_decisions": "decision_code",
    }

    _KIND_PREFIXES = {
        "components": "CMP-",
        "data_entities": "ENT-",
        "apis": "API-",
        "architecture_decisions": "ADR-",
    }

    # Deterministic templates for missing artifacts. Codes are never part of a
    # template: they are allocated from each project/architecture's actual code
    # set when the artifact is added.
    _ARCH_REFINEMENT_CATALOG = {
        "incident_management": {
            "components": [
                {
                    "name": "Incident Management Service",
                    "component_type": "SERVICE",
                    "description": "Centralizes creation, retrieval, and governance of incident records used throughout the architecture.",
                    "responsibilities": ["Create and update incident records", "Maintain incident master data"],
                    "technology": "Python",
                }
            ],
            "data_entities": [
                {
                    "name": "IncidentRecord",
                    "description": "Authoritative persisted details of a reported incident and its lifecycle.",
                    "attributes": {
                        "id": "UUID",
                        "incident_code": "STRING",
                        "status": "STRING",
                        "severity": "STRING",
                        "reported_at": "TIMESTAMP",
                    },
                }
            ],
            "apis": [
                {
                    "name": "List Incidents",
                    "method": "GET",
                    "path": "/api/v1/incidents",
                    "description": "Returns the current set of tracked incidents for operators.",
                    "request_schema": {},
                    "response_schema": {"incidents": "array"},
                    "authentication_required": True,
                }
            ],
        },
        "emergency_alerts": {
            "components": [
                {
                    "name": "Alert Notification Service",
                    "component_type": "NOTIFICATION",
                    "description": "Broadcasts emergency alerts and status updates to operators and dispatch centers.",
                    "responsibilities": ["Publish emergency alerts", "Fan out alert notifications"],
                    "technology": "Python",
                }
            ],
            "data_entities": [
                {
                    "name": "AlertBroadcast",
                    "description": "A record of an emergency alert broadcast to operators and dispatch centers.",
                    "attributes": {
                        "id": "UUID",
                        "alert_message": "STRING",
                        "target_region": "STRING",
                        "broadcast_at": "TIMESTAMP",
                    },
                }
            ],
            "apis": [
                {
                    "name": "Publish Emergency Alert",
                    "method": "POST",
                    "path": "/api/v1/alerts",
                    "description": "Publishes an emergency alert for broadcast.",
                    "request_schema": {"message": "string"},
                    "response_schema": {"id": "string", "broadcast_at": "string"},
                    "authentication_required": True,
                }
            ],
        },
        "status_tracking": {
            "components": [
                {
                    "name": "Incident Status Tracker",
                    "component_type": "SERVICE",
                    "description": "Tracks incident and dispatch status transitions so operators always see the current state.",
                    "responsibilities": ["Manage incident status transitions", "Expose current status snapshots"],
                    "technology": "Python",
                }
            ],
            "data_entities": [
                {
                    "name": "DispatchStatus",
                    "description": "Tracks the current dispatch status of an incident over its lifecycle.",
                    "attributes": {
                        "id": "UUID",
                        "incident_id": "UUID",
                        "state": "STRING",
                        "updated_by": "UUID",
                        "updated_at": "TIMESTAMP",
                    },
                }
            ],
            "apis": [
                {
                    "name": "Get Incident Status",
                    "method": "GET",
                    "path": "/api/v1/incidents/{id}/status",
                    "description": "Returns the current status of a tracked incident.",
                    "request_schema": {"id": "string"},
                    "response_schema": {"status": "string"},
                    "authentication_required": True,
                }
            ],
        },
        "authorization_access": {
            "components": [
                {
                    "name": "Authorization Service",
                    "component_type": "AUTHENTICATION",
                    "description": "Enforces project-scoped permissions so only authorized actors can act on architecture resources.",
                    "responsibilities": ["Enforce project-scoped permissions", "Evaluate role-based access control"],
                    "technology": "Python",
                }
            ],
            "data_entities": [
                {
                    "name": "ProjectPermission",
                    "description": "Granular authorization rules associating project roles with permitted resources.",
                    "attributes": {
                        "id": "UUID",
                        "project_id": "UUID",
                        "role": "STRING",
                        "resource": "STRING",
                    },
                }
            ],
            "apis": [
                {
                    "name": "Check Project Permission",
                    "method": "POST",
                    "path": "/api/v1/authorization/check",
                    "description": "Verifies whether an actor may perform an action within a project.",
                    "request_schema": {"actor_id": "string", "permission": "string"},
                    "response_schema": {"allowed": "boolean"},
                    "authentication_required": True,
                }
            ],
        },
        "sos_submission": {
            "components": [
                {
                    "name": "SOS Intake Service",
                    "component_type": "BACKEND",
                    "description": "Accepts and validates incoming emergency submissions before they enter the incident pipeline.",
                    "responsibilities": ["Validate emergency submissions", "Persist distress reports"],
                    "technology": "Python",
                }
            ],
            "data_entities": [
                {
                    "name": "EmergencySubmission",
                    "description": "Raw details captured when an emergency submission is received.",
                    "attributes": {
                        "id": "UUID",
                        "reporter_id": "UUID",
                        "latitude": "FLOAT",
                        "longitude": "FLOAT",
                        "status": "STRING",
                    },
                }
            ],
            "apis": [
                {
                    "name": "Submit Emergency Request",
                    "method": "POST",
                    "path": "/api/v1/emergencies",
                    "description": "Receives an emergency submission for processing.",
                    "request_schema": {"latitude": "float", "longitude": "float"},
                    "response_schema": {"id": "string", "status": "string"},
                    "authentication_required": True,
                }
            ],
        },
        "dispatch_coordination": {
            "components": [
                {
                    "name": "Dispatch Coordination Service",
                    "component_type": "SERVICE",
                    "description": "Coordinates rescue team assignments and dispatch-center actions for active incidents.",
                    "responsibilities": ["Assign rescue teams to incidents", "Coordinate dispatch-center actions"],
                    "technology": "Python",
                }
            ],
            "data_entities": [
                {
                    "name": "DispatchAssignment",
                    "description": "Associates a rescue team with an incident for dispatch coordination.",
                    "attributes": {
                        "id": "UUID",
                        "incident_id": "UUID",
                        "team_id": "UUID",
                        "assigned_at": "TIMESTAMP",
                        "status": "STRING",
                    },
                }
            ],
            "apis": [
                {
                    "name": "Dispatch Rescue Team",
                    "method": "POST",
                    "path": "/api/v1/incidents/{id}/dispatch",
                    "description": "Assigns a rescue team to an incident.",
                    "request_schema": {"team_id": "string"},
                    "response_schema": {"assignment_id": "string", "status": "string"},
                    "authentication_required": True,
                }
            ],
        },
        "latency_performance": {
            "architecture_decisions": [
                {
                    "title": "Optimize Emergency Submission Latency",
                    "context": "Non-functional latency targets require the submission-to-display path to complete quickly.",
                    "decision": "Keep emergency handling in-process within the modular monolith and fan out status changes in memory.",
                    "rationale": "Avoids cross-service network hops while preserving traceability.",
                    "alternatives": "Dedicated message broker",
                    "consequences": "Trades horizontal isolation for lower end-to-end latency.",
                }
            ]
        },
        "data_storage": {
            "architecture_decisions": [
                {
                    "title": "Persist on PostgreSQL 15",
                    "context": "A constraint requires PostgreSQL 15-alpine conformant tables for all persisted architecture data.",
                    "decision": "Adopt PostgreSQL 15-alpine conformant tables as the canonical persistent storage engine.",
                    "rationale": "Matches the project storage constraint across architecture data entities.",
                    "alternatives": "Other SQL database engines",
                    "consequences": "All data entities are modeled as PostgreSQL-compatible tables.",
                }
            ]
        },
    }

    _TRACEABILITY_DECISION_TEMPLATE = {
        "title": "Complete Requirement Traceability",
        "context": "The refinement instruction requires every approved requirement to be traceable to an architecture artifact.",
        "decision": "Map every approved requirement to at least one appropriate architecture component, data entity, API, or decision.",
        "rationale": "Guarantees auditable coverage from approved requirements down to design artifacts without inventing codes.",
        "alternatives": "Leaving partial requirement coverage",
        "consequences": "Requirement coverage emerges from real artifact mappings and stays consistent with validation.",
    }

    # Deterministic project-planning vocabulary. Fixed iteration order keeps the
    # generated plan stable across repeated calls with identical input.
    _PLANNING_REQUIREMENT_TOPIC_ORDER = (
        "data_storage",
        "authorization_access",
        "sos_submission",
        "emergency_alerts",
        "status_tracking",
        "dispatch_coordination",
        "incident_management",
        "latency_performance",
    )

    # Stricter planning-only topic patterns (regex) used to classify approved
    # requirement text. These deliberately avoid the shared ``_TOPIC_KEYWORDS``
    # false positives such as ``coordinates`` matching ``coordinat`` or
    # ``real-time table`` matching ``table``.
    _PLANNING_TOPIC_PATTERNS = {
        "incident_management": (r"incident", r"emergenc"),
        "emergency_alerts": (r"alert", r"alarm", r"notif", r"broadcast", r"warning"),
        "status_tracking": (r"status", r"lifecycle", r"dashboard", r"active", r"real-?time"),
        "authorization_access": (
            r"authoriz",
            r"permission",
            r"access control",
            r"rbac",
            r"role-base",
            r"authentication",
        ),
        "sos_submission": (r"\bsos\b", r"distress", r"geolocation", r"coordinates"),
        "dispatch_coordination": (
            r"\bdispatch\b",
            r"agency",
            r"rescue team",
            r"coordinat(?!es)",
        ),
        "latency_performance": (
            r"latency",
            r"performance",
            r"throughput",
            r"millisecond",
            r"response time",
            r"delays",
        ),
        "data_storage": (
            r"storage",
            r"postgres",
            r"persisten",
            r"database",
            r"\btables\b",
            r"\bsql\b",
        ),
    }

    # Maps each planning topic to the plan tasks that implement/verify it.
    _PLANNING_REQUIREMENT_TASK_RULES = {
        "data_storage": ("TASK-001",),
        "authorization_access": ("TASK-002",),
        "sos_submission": ("TASK-003", "TASK-007"),
        "emergency_alerts": ("TASK-005", "TASK-007"),
        "status_tracking": ("TASK-004", "TASK-007"),
        "dispatch_coordination": ("TASK-006", "TASK-007"),
        "incident_management": ("TASK-006",),
        "latency_performance": ("TASK-005", "TASK-007"),
    }

    # Fixed, deterministic task definitions. Codes are the plan's own canonical
    # TASK-xxx identifiers; every requirement/architecture reference is derived
    # from the supplied snapshots at generation time.
    _PLANNING_TASK_CATALOG = (
        {
            "code": "TASK-001",
            "title": "Database schema and Alembic migrations",
            "description": (
                "Design and apply Alembic migrations for every approved persistence "
                "data model so incidents, alerts, dispatch state, and authorization "
                "records can be stored on PostgreSQL conformant tables."
            ),
            "task_type": "DATABASE",
            "priority": "CRITICAL",
            "estimated_effort": 8.0,
            "epic_code": "EPIC-001",
            "order_index": 1,
            "fallback_topics": ("data_storage", "incident_management"),
        },
        {
            "code": "TASK-002",
            "title": "Authentication and authorization service",
            "description": (
                "Implement authentication with project-scoped authorization so only "
                "authorized coordinators and agencies can act on approved architecture "
                "resources."
            ),
            "task_type": "SECURITY",
            "priority": "CRITICAL",
            "estimated_effort": 12.0,
            "epic_code": "EPIC-001",
            "order_index": 2,
            "fallback_topics": ("authorization_access",),
        },
        {
            "code": "TASK-003",
            "title": "SOS submission API endpoint",
            "description": (
                "Implement the SOS submission endpoint with geolocation validation and "
                "incident persistence per the approved emergency submission data model."
            ),
            "task_type": "API",
            "priority": "CRITICAL",
            "estimated_effort": 16.0,
            "epic_code": "EPIC-002",
            "order_index": 3,
            "fallback_topics": ("sos_submission", "incident_management"),
        },
        {
            "code": "TASK-004",
            "title": "Dispatch dashboard frontend and live status view",
            "description": (
                "Build the dispatcher dashboard to render active incidents and their "
                "current status using the approved incident/dashboard APIs and data."
            ),
            "task_type": "FRONTEND",
            "priority": "HIGH",
            "estimated_effort": 20.0,
            "epic_code": "EPIC-002",
            "order_index": 4,
            "fallback_topics": ("status_tracking", "dispatch_coordination"),
        },
        {
            "code": "TASK-005",
            "title": "Emergency alert and notification pipeline",
            "description": (
                "Implement the emergency alert broadcast pipeline so validated SOS "
                "submissions and status changes reach dispatcher screens without delay."
            ),
            "task_type": "BACKEND",
            "priority": "HIGH",
            "estimated_effort": 12.0,
            "epic_code": "EPIC-002",
            "order_index": 5,
            "fallback_topics": ("emergency_alerts", "latency_performance"),
        },
        {
            "code": "TASK-006",
            "title": "Dispatch coordination service integration",
            "description": (
                "Implement dispatch coordination so coordinators can assign rescue "
                "teams to active incidents and track dispatch state transitions."
            ),
            "task_type": "BACKEND",
            "priority": "HIGH",
            "estimated_effort": 12.0,
            "epic_code": "EPIC-002",
            "order_index": 6,
            "fallback_topics": ("dispatch_coordination", "incident_management"),
        },
        {
            "code": "TASK-007",
            "title": "End-to-end integration and latency verification",
            "description": (
                "Write end-to-end integration tests that exercise SOS submission, "
                "alert broadcast, dispatch coordination, and explicitly verify the "
                "SOS-to-dispatcher-screen latency requirement is met."
            ),
            "task_type": "TESTING",
            "priority": "HIGH",
            "estimated_effort": 8.0,
            "epic_code": "EPIC-002",
            "order_index": 7,
            "fallback_topics": (
                "latency_performance",
                "sos_submission",
                "status_tracking",
                "dispatch_coordination",
                "emergency_alerts",
            ),
        },
    )

    # Fixed, deterministic dependency graph (forward-only, no cycles).
    _PLANNING_DEPENDENCIES = (
        {
            "predecessor_task_code": "TASK-001",
            "successor_task_code": "TASK-002",
            "dependency_type": "BLOCKS",
            "description": "Authentication persistence requires the database schema.",
        },
        {
            "predecessor_task_code": "TASK-001",
            "successor_task_code": "TASK-003",
            "dependency_type": "BLOCKS",
            "description": "Database schema must be applied before the SOS API can persist incidents.",
        },
        {
            "predecessor_task_code": "TASK-002",
            "successor_task_code": "TASK-004",
            "dependency_type": "BLOCKS",
            "description": "Authorized coordinators require the authentication/authorization service.",
        },
        {
            "predecessor_task_code": "TASK-003",
            "successor_task_code": "TASK-004",
            "dependency_type": "DEPENDS_ON",
            "description": "The dashboard visualizes incidents created through the SOS submission API.",
        },
        {
            "predecessor_task_code": "TASK-003",
            "successor_task_code": "TASK-005",
            "dependency_type": "DEPENDS_ON",
            "description": "The alert pipeline broadcasts incidents submitted through the SOS API.",
        },
        {
            "predecessor_task_code": "TASK-003",
            "successor_task_code": "TASK-006",
            "dependency_type": "DEPENDS_ON",
            "description": "Dispatch coordination assigns teams to validated SOS incidents.",
        },
        {
            "predecessor_task_code": "TASK-005",
            "successor_task_code": "TASK-007",
            "dependency_type": "BLOCKS",
            "description": "End-to-end latency tests exercise the alert broadcast path.",
        },
        {
            "predecessor_task_code": "TASK-004",
            "successor_task_code": "TASK-007",
            "dependency_type": "BLOCKS",
            "description": "Latency verification requires the dispatcher dashboard rendering path.",
        },
        {
            "predecessor_task_code": "TASK-006",
            "successor_task_code": "TASK-007",
            "dependency_type": "BLOCKS",
            "description": "Integration tests cover the dispatch coordination flow.",
        },
    )

    def __init__(self, mode: str = "VALID", latency: float = 0.05):
        if mode not in self.GENERATION_MODES:
            raise ValueError(f"Unknown MockProvider mode: {mode!r}.")
        self.mode = mode
        self.latency = latency
        self.call_count = 0
        self.last_system_instruction: Any = None
        self.last_user_prompt: Any = None
        self.last_response_schema: Any = None

    async def generate_structured(
        self,
        system_instruction: str,
        user_prompt: str,
        response_schema: Dict[str, Any]
    ) -> Dict[str, Any]:
        # Simulate small network latency
        await asyncio.sleep(self.latency)

        self.call_count += 1
        self.last_system_instruction = system_instruction
        self.last_user_prompt = user_prompt
        self.last_response_schema = response_schema

        if "Trigger failure payload" in user_prompt:
            from ai_engine.providers.base import LLMProviderError
            raise LLMProviderError("Simulated LLM provider failure.")

        if response_schema.get("title") == "GenerationSpecification":
            if self.mode == "CANONICAL":
                return self._valid_generation_response()
            if self.mode != "VALID":
                return self._invalid_generation_response()
            mock_data = {
                "schema_version": "1.0",
                "application": {
                    "name": "Rescue Coordination Application",
                    "description": (
                        "A web application for coordinating rescue operations "
                        "and resource allocation."
                    ),
                    "code": "rescue-coordination",
                    "version": "1.0"
                },
                "modules": [
                    {
                        "code": "api",
                        "name": "Public API",
                        "description": "HTTP interface for incident reporting.",
                        "module_type": "BACKEND",
                        "traceability": {
                            "requirement_codes": ["FR-001"],
                            "architecture_component_codes": ["CMP-001"],
                            "task_codes": ["TASK-001"]
                        }
                    },
                    {
                        "code": "data",
                        "name": "Data Layer",
                        "description": "Persistence for incidents and resources.",
                        "module_type": "BACKEND",
                        "traceability": {
                            "requirement_codes": ["FR-001"],
                            "architecture_data_entity_codes": ["ENT-001"],
                            "task_codes": ["TASK-002"]
                        }
                    }
                ],
                "artifacts": [
                    {
                        "code": "app_entry",
                        "path": "api/main.py",
                        "artifact_type": "SOURCE",
                        "description": "Application entry point wiring routes and middleware.",
                        "module_code": "api",
                        "language": "python",
                        "purpose": "Bootstraps the web application.",
                        "traceability": {
                            "requirement_codes": ["FR-001"],
                            "architecture_component_codes": ["CMP-001"],
                            "architecture_api_codes": ["API-001"],
                            "task_codes": ["TASK-001"]
                        }
                    },
                    {
                        "code": "reporting_router",
                        "path": "api/routers/reporting.py",
                        "artifact_type": "API",
                        "description": "Routing layer for incident reporting endpoints.",
                        "module_code": "api",
                        "language": "python",
                        "purpose": "Declares HTTP routes for incident submission.",
                        "dependencies": [
                            {
                                "source_artifact_code": "reporting_router",
                                "target_artifact_code": "reporting_service",
                                "dependency_type": "IMPORT",
                                "description": "Router delegates to the reporting service."
                            }
                        ],
                        "traceability": {
                            "requirement_codes": ["FR-001"],
                            "architecture_api_codes": ["API-001"],
                            "task_codes": ["TASK-001"]
                        }
                    },
                    {
                        "code": "reporting_service",
                        "path": "api/services/reporting.py",
                        "artifact_type": "SOURCE",
                        "description": "Incident reporting business logic.",
                        "module_code": "api",
                        "language": "python",
                        "purpose": "Validates and orchestrates incident reporting.",
                        "dependencies": [
                            {
                                "source_artifact_code": "reporting_service",
                                "target_artifact_code": "incident_store",
                                "dependency_type": "IMPORT",
                                "description": "Service calls the incident repository."
                            }
                        ],
                        "traceability": {
                            "requirement_codes": ["FR-001"],
                            "architecture_component_codes": ["CMP-002"],
                            "task_codes": ["TASK-001"]
                        }
                    },
                    {
                        "code": "incident_store",
                        "path": "data/repositories/incident_store.py",
                        "artifact_type": "SOURCE",
                        "description": "Repository for incident persistence.",
                        "module_code": "data",
                        "language": "python",
                        "purpose": "Persists incident records.",
                        "traceability": {
                            "requirement_codes": ["FR-001"],
                            "architecture_data_entity_codes": ["ENT-001"],
                            "task_codes": ["TASK-002"]
                        }
                    },
                    {
                        "code": "incident_model",
                        "path": "data/models/incident.py",
                        "artifact_type": "DATABASE",
                        "description": "Incident data model definition.",
                        "module_code": "data",
                        "language": "python",
                        "purpose": "Defines the incident entity structure.",
                        "traceability": {
                            "requirement_codes": ["FR-001"],
                            "architecture_data_entity_codes": ["ENT-001"],
                            "task_codes": ["TASK-002"]
                        }
                    }
                ],
                "external_dependencies": [
                    {
                        "name": "web_app_framework",
                        "version_constraint": "~=1.2",
                        "ecosystem": "pypi",
                        "description": "HTTP application framework."
                    },
                    {
                        "name": "object_relational_mapper",
                        "version_constraint": "~=2.0",
                        "ecosystem": "pypi",
                        "description": "Database access layer."
                    },
                    {
                        "name": "http_client",
                        "version_constraint": ">=0.5",
                        "ecosystem": "pypi",
                        "description": "Outbound HTTP client."
                    }
                ],
                "traceability": {
                    "requirement_codes": ["FR-001"],
                    "architecture_component_codes": ["CMP-001", "CMP-002"],
                    "architecture_api_codes": ["API-001"],
                    "architecture_data_entity_codes": ["ENT-001"],
                    "task_codes": ["TASK-001", "TASK-002"]
                },
                "template_provenance": {
                    "template_code": "rescue-coordination-webapp",
                    "template_version": "1.0"
                },
                "technology_profile_provenance": {
                    "technology_profile_code": "python-http-api-stack",
                    "technology_profile_version": "1.0"
                },
                "project_plan_provenance": {
                    "project_plan_id": "plan-2024-001",
                    "project_plan_version": "1.0",
                    "task_codes": ["TASK-001", "TASK-002"]
                },
                "_metadata": {
                    "model_provider": "mock",
                    "model_name": "mock-model",
                    "latency_ms": 80,
                    "input_tokens": 300,
                    "output_tokens": 700,
                    "total_tokens": 1000
                }
            }
            self._adapt_to_supplied_context(mock_data, user_prompt)
            return mock_data

        if response_schema.get("title") == "ArchitectureAnalysisResult":
            if "Existing Source Architecture (refinement base):" in user_prompt:
                return self._refine_architecture_response(user_prompt)

            mock_data = {
                "architecture_style": "MODULAR_MONOLITH",
                "architecture_summary": "A modular monolith architecture containing components for public SOS broadcast and dispatch centers.",
                "components": [
                    {
                        "component_code": "CMP-001",
                        "name": "Citizen Portal",
                        "component_type": "FRONTEND",
                        "description": "User portal for SOS alert triggers.",
                        "responsibilities": ["Citizen auth", "SOS submission"],
                        "technology": "React + TS"
                    },
                    {
                        "component_code": "CMP-002",
                        "name": "API Gateway",
                        "component_type": "BACKEND",
                        "description": "Exposes endpoints for incoming client dispatches.",
                        "responsibilities": ["Routing API payloads", "CORS validation"],
                        "technology": "FastAPI"
                    },
                    {
                        "component_code": "CMP-003",
                        "name": "Emergency Service",
                        "component_type": "SERVICE",
                        "description": "Main business transactions container.",
                        "responsibilities": ["Validate coordinates", "Process allocations"],
                        "technology": "Python"
                    }
                ],
                "component_relationships": [
                    {
                        "source_component_code": "CMP-001",
                        "target_component_code": "CMP-002",
                        "relationship_type": "CALLS",
                        "description": "Citizen Portal sends SOS posts to API Gateway."
                    },
                    {
                        "source_component_code": "CMP-002",
                        "target_component_code": "CMP-003",
                        "relationship_type": "CALLS",
                        "description": "API Gateway forwards distress requests to Emergency Service."
                    }
                ],
                "data_entities": [
                    {
                        "entity_code": "ENT-001",
                        "name": "EmergencyIncident",
                        "description": "Represents emergency distress metadata.",
                        "attributes": {
                            "id": "UUID",
                            "citizen_id": "UUID",
                            "latitude": "FLOAT",
                            "longitude": "FLOAT"
                        }
                    }
                ],
                "apis": [
                    {
                        "api_code": "API-001",
                        "name": "Submit Geolocation SOS",
                        "method": "POST",
                        "path": "/api/v1/incidents/sos",
                        "description": "Main route for mobile citizens to send SOS coordinates.",
                        "request_schema": {
                            "latitude": "float",
                            "longitude": "float"
                        },
                        "response_schema": {
                            "id": "string",
                            "status": "string"
                        },
                        "authentication_required": True
                    }
                ],
                "architecture_decisions": [
                    {
                        "decision_code": "ADR-001",
                        "title": "Use Modular Monolith style",
                        "context": "Needs rapid setup and simple verification gates.",
                        "decision": "Use Modular Monolith rather than event-driven microservices.",
                        "rationale": "Keeps dev speeds high and mitigates complex cloud network delays.",
                        "alternatives": "Microservices",
                        "consequences": "Simplified database setup, high initial developer velocity."
                    }
                ],
                "requirement_mappings": [
                    {
                        "artifact_code": "CMP-003",
                        "requirement_code": "FR-001"
                    },
                    {
                        "artifact_code": "ENT-001",
                        "requirement_code": "FR-001"
                    },
                    {
                        "artifact_code": "API-001",
                        "requirement_code": "FR-001"
                    },
                    {
                        "artifact_code": "ADR-001",
                        "requirement_code": "FR-001"
                    }
                ],
                "assumptions": ["A secure database instance is operational."],
                "risks": ["Under high concurrent flash floods, connection pools might load heavily."],
                "ambiguities": ["Can requests be submitted anonymously?"],
                "_metadata": {
                    "model_provider": "mock",
                    "model_name": "mock-model",
                    "latency_ms": 100,
                    "input_tokens": 150,
                    "output_tokens": 250,
                    "total_tokens": 400
                }
            }
            return mock_data

        if response_schema.get("title") == "ProjectPlanningResult":
            planned = self._planning_response(user_prompt)
            if planned is not None:
                return planned
            mock_data = {
                "plan_title": "FloodShield Implementation Plan v1",
                "plan_summary": (
                    "A structured implementation plan for the FloodShield flood management system, "
                    "covering citizen SOS submission, incident dispatch, and infrastructure setup."
                ),
                "milestones": [
                    {
                        "code": "M-001",
                        "name": "Foundation & Infrastructure",
                        "description": "Establish project skeleton, database schemas, and CI/CD pipelines.",
                        "order_index": 1
                    },
                    {
                        "code": "M-002",
                        "name": "Core Feature Implementation",
                        "description": "Implement citizen SOS submission, incident dispatch dashboard, and rescue coordination APIs.",
                        "order_index": 2
                    }
                ],
                "epics": [
                    {
                        "code": "EPIC-001",
                        "name": "Project Infrastructure Setup",
                        "description": "Database, authentication, and DevOps scaffolding.",
                        "priority": "CRITICAL",
                        "milestone_code": "M-001",
                        "order_index": 1
                    },
                    {
                        "code": "EPIC-002",
                        "name": "Citizen SOS & Dispatch",
                        "description": "End-to-end SOS submission and dispatch dashboard implementation.",
                        "priority": "HIGH",
                        "milestone_code": "M-002",
                        "order_index": 2
                    }
                ],
                "tasks": [
                    {
                        "code": "TASK-001",
                        "title": "Database schema and Alembic migrations",
                        "description": "Design and apply Alembic migrations for incidents, users, and dispatch tables.",
                        "task_type": "DATABASE",
                        "priority": "CRITICAL",
                        "epic_code": "EPIC-001",
                        "parent_task_code": None,
                        "estimated_effort": 8.0,
                        "effort_unit": "HOURS",
                        "order_index": 1
                    },
                    {
                        "code": "TASK-002",
                        "title": "Authentication service implementation",
                        "description": "Implement JWT-based auth with Argon2id password hashing.",
                        "task_type": "BACKEND",
                        "priority": "CRITICAL",
                        "epic_code": "EPIC-001",
                        "parent_task_code": None,
                        "estimated_effort": 12.0,
                        "effort_unit": "HOURS",
                        "order_index": 2
                    },
                    {
                        "code": "TASK-003",
                        "title": "SOS submission API endpoint",
                        "description": "Implement POST /api/v1/incidents/sos with geolocation validation and incident persistence.",
                        "task_type": "API",
                        "priority": "CRITICAL",
                        "epic_code": "EPIC-002",
                        "parent_task_code": None,
                        "estimated_effort": 16.0,
                        "effort_unit": "HOURS",
                        "order_index": 3
                    },
                    {
                        "code": "TASK-004",
                        "title": "Dispatch dashboard frontend",
                        "description": "Build React dashboard component for coordinators to view and manage active SOS incidents.",
                        "task_type": "FRONTEND",
                        "priority": "HIGH",
                        "epic_code": "EPIC-002",
                        "parent_task_code": None,
                        "estimated_effort": 20.0,
                        "effort_unit": "HOURS",
                        "order_index": 4
                    },
                    {
                        "code": "TASK-005",
                        "title": "SOS endpoint integration tests",
                        "description": "Write pytest integration tests covering SOS submission, validation, and dispatch status transitions.",
                        "task_type": "TESTING",
                        "priority": "HIGH",
                        "epic_code": "EPIC-002",
                        "parent_task_code": "TASK-003",
                        "estimated_effort": 8.0,
                        "effort_unit": "HOURS",
                        "order_index": 5
                    }
                ],
                "dependencies": [
                    {
                        "predecessor_task_code": "TASK-001",
                        "successor_task_code": "TASK-003",
                        "dependency_type": "BLOCKS",
                        "description": "Database schema must be applied before the SOS API can persist incidents."
                    }
                ],
                "requirement_mappings": [
                    {
                        "requirement_code": "FR-001",
                        "milestone_codes": ["M-002"],
                        "epic_codes": ["EPIC-002"],
                        "task_codes": ["TASK-003", "TASK-005"]
                    },
                    {
                        "requirement_code": "FR-002",
                        "milestone_codes": ["M-002"],
                        "epic_codes": ["EPIC-002"],
                        "task_codes": ["TASK-004"]
                    }
                ],
                "architecture_mappings": [
                    {
                        "task_code": "TASK-001",
                        "component_codes": ["CMP-003"],
                        "api_codes": [],
                        "data_entity_codes": ["ENT-001"]
                    },
                    {
                        "task_code": "TASK-003",
                        "component_codes": ["CMP-002", "CMP-003"],
                        "api_codes": ["API-001"],
                        "data_entity_codes": ["ENT-001"]
                    }
                ],
                "assumptions": [
                    "A running PostgreSQL instance is available on the development environment.",
                    "CI/CD pipeline setup will use GitHub Actions with Docker Compose for integration testing."
                ],
                "risks": [
                    "High concurrent SOS submissions during active flood events may overload connection pools.",
                    "Mobile GPS accuracy in dense urban flood zones may degrade coordinate precision."
                ],
                "ambiguities": [
                    "Should anonymous SOS submission be supported or require citizen registration?",
                    "Is offline incident caching on mobile required for the MVP scope?"
                ],
                "_metadata": {
                    "model_provider": "mock",
                    "model_name": "mock-model",
                    "latency_ms": 50,
                    "input_tokens": 200,
                    "output_tokens": 500,
                    "total_tokens": 700
                }
            }
            return mock_data

        mock_data = {
            "actors": [
                {
                    "name": "Citizen",
                    "description": "A person affected by the disaster who needs assistance or reporting tools.",
                    "actor_type": "HUMAN"
                },
                {
                    "name": "Rescue Team",
                    "description": "Field operations teams that coordinate rescue and relief missions.",
                    "actor_type": "HUMAN"
                },
                {
                    "name": "Weather Service API",
                    "description": "External system providing precipitation data.",
                    "actor_type": "EXTERNAL_SERVICE"
                }
            ],
            "functional_requirements": [
                {
                    "requirement_code": "FR-001",
                    "title": "Citizen SOS Submission",
                    "description": "Allows users to submit distress alerts containing coordinates, phone number, and situation details.",
                    "requirement_type": "FUNCTIONAL",
                    "priority": "CRITICAL"
                },
                {
                    "requirement_code": "FR-002",
                    "title": "Incident Dispatch Dashboard",
                    "description": "Provides rescue coordinators with a real-time table of active alerts for agency dispatch.",
                    "requirement_type": "FUNCTIONAL",
                    "priority": "HIGH"
                }
            ],
            "non_functional_requirements": [
                {
                    "requirement_code": "NFR-001",
                    "title": "SOS Transmission Latency",
                    "description": "SOS reports must be broadcast and visualised on dispatcher screens in less than 2 seconds.",
                    "requirement_type": "NON_FUNCTIONAL",
                    "priority": "HIGH"
                }
            ],
            "constraints": [
                {
                    "requirement_code": "CON-001",
                    "title": "PostgreSQL 15 Local Storage",
                    "description": "The persistent storage engine must utilize PostgreSQL 15-alpine conformant tables.",
                    "requirement_type": "CONSTRAINT",
                    "priority": "MEDIUM"
                }
            ],
            "use_cases": [
                {
                    "use_case_code": "UC-001",
                    "title": "Report Emergency SOS",
                    "description": "A citizen triggers an SOS from their device, broadcasting distress coordinates to dispatch centers.",
                    "actor_name": "Citizen",
                    "priority": "CRITICAL",
                    "related_requirement_codes": ["FR-001"]
                },
                {
                    "use_case_code": "UC-002",
                    "title": "Coordinate Rescue Mission",
                    "description": "A coordinator dispatches a field team to a validated distress location.",
                    "actor_name": "Rescue Team",
                    "priority": "HIGH",
                    "related_requirement_codes": ["FR-002"]
                }
            ],
            "user_stories": [
                {
                    "story_code": "US-001",
                    "title": "Emergency SOS broadcast",
                    "story": "As a citizen, I want to submit an SOS request so that rescue teams can respond to my emergency.",
                    "priority": "CRITICAL",
                    "related_requirement_code": "FR-001",
                    "acceptance_criteria": [
                        "Given a registered citizen, When the citizen submits an SOS request, Then the system should create an emergency incident.",
                        "Given an SOS submission, When coordinates are invalid, Then the request should be rejected with a schema boundary error."
                    ]
                },
                {
                    "story_code": "US-002",
                    "title": "Dispatcher list mapping",
                    "story": "As a coordinator, I want to view active SOS incidents so that I can dispatch help.",
                    "priority": "HIGH",
                    "related_requirement_code": "FR-002",
                    "acceptance_criteria": [
                        "Given active incidents in the database, When the dashboard loads, Then they should show up ordered by severity."
                    ]
                }
            ],
            "assumptions": [
                "Field workers have active cellular connections or fallback offline caches."
            ],
            "ambiguities": [
                "Should coordinates rely entirely on device GPS, or can citizens manually type addresses?"
            ],
            "risks": [
                "High request volume during flash flooding could strain connection pools."
            ],
            "_metadata": {
                "model_provider": "mock",
                "model_name": "mock-model",
                "latency_ms": 50,
                "input_tokens": 150,
                "output_tokens": 300,
                "total_tokens": 450
            }
        }
        return mock_data

    def _refine_architecture_response(self, user_prompt: str) -> Dict[str, Any]:
        """Deterministic refinement response computed from the source snapshot
        and approved-requirement context embedded in the prompt (no randomness,
        time, UUIDs, environment, or network state). Preserves the source
        architecture's artifacts and keeps only requirement mappings that point
        to currently approved requirements.

        When the ``Refinement Instruction`` is an expansion request (complete
        traceability, incident management, emergency alerts, status tracking,
        authorization/access control, SOS submission, dispatch coordination,
        latency/performance), the response additionally applies that
        instruction by adding deterministic missing artifacts mapped only to
        requirement codes supplied in the prompt. Other instructions keep the
        legacy preserve-in-place behavior.
        """
        ctx = self._extract_refinement_context(user_prompt)
        source = ctx.get("source_architecture", {})
        instruction = ctx.get("refinement_instruction", "")
        approved = self._extract_approved_requirements(user_prompt)
        approved_codes = {
            r.get("requirement_code")
            for r in approved
            if r.get("requirement_code")
        }
        if not approved_codes:
            approved_codes = self._extract_approved_requirement_codes(user_prompt)

        base_mappings = source.get("requirement_mappings", [])
        kept_mappings = [
            m
            for m in base_mappings
            if m.get("requirement_code") in approved_codes
        ] if approved_codes else list(base_mappings)

        summary = source.get("description") or "Modular monolith architecture."
        marker = self._normalize_instruction(instruction)
        refined_summary = summary if not marker else f"{summary}\n\nRefined per instruction: {marker}"

        result = {
            "architecture_style": source.get("architecture_style", "MODULAR_MONOLITH"),
            "architecture_summary": refined_summary,
            "components": list(source.get("components", [])),
            "component_relationships": list(source.get("component_relationships", [])),
            "data_entities": list(source.get("data_entities", [])),
            "apis": list(source.get("apis", [])),
            "architecture_decisions": list(source.get("architecture_decisions", [])),
            "requirement_mappings": kept_mappings,
            "assumptions": ["Refinement preserves the existing source architecture decisions."],
            "risks": ["Refinement is based on the existing DRAFT architecture snapshot."],
            "ambiguities": ["No additional ambiguities introduced by refinement."],
            "_metadata": {
                "model_provider": "mock",
                "model_name": "mock-model",
                "latency_ms": 100,
                "input_tokens": 250,
                "output_tokens": 350,
                "total_tokens": 600,
            },
        }

        if approved and self._is_expansion_instruction(instruction):
            self._apply_expansion(result, source, approved, instruction)
        return result

    def _apply_expansion(
        self,
        result: Dict[str, Any],
        source: Dict[str, Any],
        approved: List[Dict[str, Any]],
        instruction: str,
    ) -> None:
        """Deterministically apply an expansion refinement instruction.

        Adds only the artifacts that are genuinely missing relative to the
        supplied base architecture (per artifact kind and topic), preserving
        every valid base artifact. New artifact codes are allocated from the
        code sets already present in the supplied source snapshot, and every
        new traceability link references only approved requirement codes
        supplied in the prompt.
        """
        existing_codes: Dict[str, set] = {
            "components": {
                c.get("component_code")
                for c in source.get("components", [])
                if c.get("component_code")
            },
            "data_entities": {
                e.get("entity_code")
                for e in source.get("data_entities", [])
                if e.get("entity_code")
            },
            "apis": {
                a.get("api_code")
                for a in source.get("apis", [])
                if a.get("api_code")
            },
            "architecture_decisions": {
                d.get("decision_code")
                for d in source.get("architecture_decisions", [])
                if d.get("decision_code")
            },
        }

        req_topics: Dict[str, set] = {}
        for req in approved:
            code = req.get("requirement_code")
            if not code:
                continue
            req_topics[code] = self._classify_topics(
                req.get("title") or "",
                req.get("description") or "",
            )

        requested_topics = set(self._classify_topics(instruction))
        for topics in req_topics.values():
            requested_topics.update(topics)

        added_by_topic: Dict[str, list] = {}
        for topic in self._ARCH_REFINEMENT_TOPIC_ORDER:
            if topic not in requested_topics:
                continue
            catalog = self._ARCH_REFINEMENT_CATALOG.get(topic)
            if not catalog:
                continue
            topic_added = []
            for kind in self._CATALOG_KINDS:
                existing_names = self._artifact_names(source, kind)
                if existing_names and any(
                    self._artifact_has_topic_marker(name, topic)
                    for name in existing_names
                ):
                    continue
                for template in catalog.get(kind, []):
                    code = self._allocate_code(
                        existing_codes[kind],
                        self._KIND_PREFIXES[kind],
                    )
                    artifact = dict(template)
                    artifact[self._KIND_CODES[kind]] = code
                    result[kind].append(artifact)
                    existing_codes[kind].add(code)
                    topic_added.append((kind, artifact))
            if topic_added:
                added_by_topic[topic] = topic_added

        seen = {
            (m.get("artifact_code"), m.get("requirement_code"))
            for m in result["requirement_mappings"]
        }
        for topic in self._ARCH_REFINEMENT_TOPIC_ORDER:
            for kind, artifact in added_by_topic.get(topic, []):
                art_code = artifact[self._KIND_CODES[kind]]
                for req in approved:
                    code = req.get("requirement_code")
                    if not code or topic not in req_topics.get(code, set()):
                        continue
                    key = (art_code, code)
                    if key in seen:
                        continue
                    result["requirement_mappings"].append({
                        "artifact_code": art_code,
                        "requirement_code": code,
                    })
                    seen.add(key)

        mapped_codes = {m["requirement_code"] for m in result["requirement_mappings"]}
        missing = [
            r["requirement_code"]
            for r in approved
            if r.get("requirement_code") and r["requirement_code"] not in mapped_codes
        ]
        if missing:
            traceability_code = self._find_or_create_traceability_decision(
                result, existing_codes["architecture_decisions"]
            )
            for code in missing:
                result["requirement_mappings"].append({
                    "artifact_code": traceability_code,
                    "requirement_code": code,
                })

    def _find_or_create_traceability_decision(
        self,
        result: Dict[str, Any],
        existing_decision_codes: set,
    ) -> str:
        """Return the code of the traceability ADR, creating it once if needed."""
        for decision in result.get("architecture_decisions", []):
            if "traceability" in (decision.get("title") or "").lower():
                code = decision.get("decision_code")
                if code:
                    return code
        code = self._allocate_code(existing_decision_codes, "ADR-")
        result["architecture_decisions"].append(
            dict(self._TRACEABILITY_DECISION_TEMPLATE, decision_code=code)
        )
        existing_decision_codes.add(code)
        return code

    @classmethod
    def _is_expansion_instruction(cls, instruction: str) -> bool:
        if not instruction:
            return False
        normalized = " ".join(instruction.split()).lower()
        if cls._classify_topics(normalized):
            return True
        return any(term in normalized for term in cls._EXPANSION_INSTRUCTION_TERMS)

    @staticmethod
    def _classify_topics(*texts: str) -> set:
        """Return the set of refinement topics referenced by the supplied text."""
        haystack = " ".join(texts).lower()
        topics = set()
        for topic, keywords in MockProvider._TOPIC_KEYWORDS.items():
            if any(keyword in haystack for keyword in keywords):
                topics.add(topic)
        return topics

    @staticmethod
    def _classify_planning_topics(*texts: str) -> set:
        """Return the set of planning topics referenced by requirement text,
        using the stricter planning-only regex patterns."""
        haystack = " ".join(texts).lower()
        topics = set()
        for topic, patterns in MockProvider._PLANNING_TOPIC_PATTERNS.items():
            if any(re.search(pattern, haystack) for pattern in patterns):
                topics.add(topic)
        return topics

    @staticmethod
    def _artifact_has_topic_marker(name: str, topic: str) -> bool:
        markers = MockProvider._TOPIC_NAME_MARKERS.get(topic, ())
        lowered = name.lower()
        return any(marker in lowered for marker in markers)

    @staticmethod
    def _artifact_names(source: Dict[str, Any], kind: str) -> list:
        names = []
        for artifact in source.get(kind, []):
            name = artifact.get("name") or artifact.get("title")
            if name:
                names.append(name)
        return names

    @staticmethod
    def _allocate_code(existing_codes: set, prefix: str) -> str:
        largest = 0
        for code in existing_codes:
            digits = re.findall(r"\d+", code or "")
            if digits:
                largest = max(largest, int(digits[-1]))
        candidate = largest + 1
        while f"{prefix}{candidate:03d}" in existing_codes:
            candidate += 1
        return f"{prefix}{candidate:03d}"

    @staticmethod
    def _adapt_to_supplied_context(
        mock_data: Dict[str, Any],
        user_prompt: str,
    ) -> None:
        """Derive provenance and traceability from the generation context.

        In ``VALID`` mode the deterministic mock models a real provider: it
        reads the application template, technology profile, requirements,
        architecture, and project-plan snapshots the
        ``GenerationSpecificationAgent`` embedded in the user prompt and:

          - references exactly those supplied template/profile definitions in
            the generated specification's provenance,
          - rewrites every referenced requirement/component/API/entity/task
            code to a code that exists in the supplied source snapshots, and
          - when the supplied project-plan snapshot carries mapping tables
            (``requirement_mappings`` and ``architecture_mappings``), derives
            each module/artifact's requirement/component/API/entity references
            from the codes linked to the task codes that module/artifact
            references (the approved plan is the authoritative task-level
            traceability source; the union of all referenced tasks' mappings
            replaces the canned reference lists).

        This keeps the validity of the canonical response tied to the actual
        generation context instead of hardcoded codes. Prompts without the
        snapshot blocks keep the stable legacy defaults, so direct provider
        calls without a generation context stay deterministic. ``mock_data``
        is a fresh per-call literal, so the in-place mutation is safe.
        """
        supplied = MockProvider._extract_supplied_provenance(user_prompt)
        plan = MockProvider._extract_supplied_plan_provenance(user_prompt)
        if not supplied and not plan:
            return
        template = mock_data.get("template_provenance", {})
        profile = mock_data.get("technology_profile_provenance", {})
        plan_provenance = mock_data.get("project_plan_provenance")
        for key in ("template_code", "template_version"):
            if key in supplied:
                template[key] = supplied[key]
        for key in ("technology_profile_code", "technology_profile_version"):
            if key in supplied:
                profile[key] = supplied[key]
        if isinstance(plan_provenance, dict):
            for key in ("project_plan_id", "project_plan_version"):
                if key in plan:
                    plan_provenance[key] = plan[key]
        context = MockProvider._extract_supplied_context(user_prompt)
        mappings = MockProvider._extract_supplied_plan_mappings(user_prompt)
        if mappings is not None:
            MockProvider._apply_plan_mapping_traceability(mock_data, mappings)
        MockProvider._rewrite_code_references(mock_data, context)

    @staticmethod
    def _extract_supplied_provenance(user_prompt: str) -> Dict[str, Any]:
        """Read template/profile provenance codes from the agent's prompt.

        The ``GenerationSpecificationAgent`` embeds the approved source
        snapshots as labeled indented JSON at the end of the user prompt:

            "Application Template:\n{...}\n\nTechnology Profile:\n{...}"

        This mirrors ``_extract_refinement_context`` and returns the exact
        template and technology profile code/version the generation context
        supplied, or ``{}`` when the prompt does not carry those blocks.
        """
        template_marker = "Application Template:\n"
        profile_marker = "\n\nTechnology Profile:\n"
        if not isinstance(user_prompt, str):
            return {}
        if template_marker not in user_prompt:
            return {}
        rest = user_prompt.split(template_marker, 1)[1]
        if profile_marker not in rest:
            return {}
        template_json, profile_part = rest.split(profile_marker, 1)

        supplied: Dict[str, Any] = {}
        template = MockProvider._safe_json_object(template_json)
        if template.get("template_code"):
            supplied["template_code"] = template["template_code"]
        if template.get("template_version"):
            supplied["template_version"] = template["template_version"]
        profile = MockProvider._safe_json_object(profile_part)
        if profile.get("technology_profile_code"):
            supplied["technology_profile_code"] = profile["technology_profile_code"]
        if profile.get("technology_profile_version"):
            supplied["technology_profile_version"] = profile["technology_profile_version"]
        return supplied

    @staticmethod
    def _extract_supplied_plan_provenance(user_prompt: str) -> Dict[str, Any]:
        """Read project-plan provenance from the agent's prompt.

        The ``GenerationSpecificationAgent`` embeds the approved project-plan
        snapshot as labeled indented JSON (``Approved Project Plan Snapshot:``)
        carrying ``plan_id`` and ``plan_version`` in exactly the form the
        generation validator compares against: ``project_plan_id`` must equal
        the supplied plan id and ``project_plan_version`` must equal
        ``str(plan.version)``.

        Mirrors ``_extract_supplied_provenance`` and returns ``{}`` when the
        block is missing or malformed so prompts without a plan snapshot keep
        the stable legacy defaults.
        """
        if not isinstance(user_prompt, str):
            return {}
        plan = MockProvider._parse_json_block(
            user_prompt, "Approved Project Plan Snapshot:\n"
        )
        if not isinstance(plan, dict):
            return {}
        supplied: Dict[str, Any] = {}
        if plan.get("plan_id"):
            supplied["project_plan_id"] = plan["plan_id"]
        if plan.get("plan_version"):
            supplied["project_plan_version"] = plan["plan_version"]
        return supplied

    @staticmethod
    def _safe_json_object(raw: str) -> Dict[str, Any]:
        """Parse ``raw`` as a JSON object, returning ``{}`` on any failure."""
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    @staticmethod
    def _parse_json_block(user_prompt: str, marker: str) -> Any:
        """Decode the indented JSON block that follows ``marker``, or ``None``."""
        if marker not in user_prompt:
            return None
        rest = user_prompt.split(marker, 1)[1]
        pos = 0
        while pos < len(rest) and rest[pos] in " \t\r\n":
            pos += 1
        if rest[pos : pos + 1] not in ("[", "{"):
            return None
        try:
            obj, _ = json.JSONDecoder().raw_decode(rest, pos)
        except ValueError:
            return None
        return obj

    @staticmethod
    def _extract_supplied_context(user_prompt: str) -> Dict[str, set]:
        """Read the real source-code sets from the agent's prompt.

        Mirrors ``_extract_supplied_provenance`` for the remaining snapshots
        the ``GenerationSpecificationAgent`` embeds (requirements,
        architecture, and project plan) and returns the exact codes the
        generation context supplied. Missing or malformed blocks are skipped,
        returning only the categories that could be parsed.
        """
        context: Dict[str, set] = {}
        requirements = MockProvider._parse_json_block(
            user_prompt, "Approved Requirements Snapshot:\n"
        )
        if isinstance(requirements, list):
            context["requirements"] = {
                r.get("requirement_code")
                for r in requirements
                if r.get("requirement_code")
            }
        architecture = MockProvider._parse_json_block(
            user_prompt, "Approved Architecture Snapshot:\n"
        )
        if isinstance(architecture, dict):
            context["components"] = {
                c.get("component_code")
                for c in architecture.get("components", [])
                if c.get("component_code")
            }
            context["apis"] = {
                a.get("api_code")
                for a in architecture.get("apis", [])
                if a.get("api_code")
            }
            context["entities"] = {
                e.get("entity_code")
                for e in architecture.get("data_entities", [])
                if e.get("entity_code")
            }
        plan = MockProvider._parse_json_block(
            user_prompt, "Approved Project Plan Snapshot:\n"
        )
        if isinstance(plan, dict):
            tasks = set()
            for task in plan.get("tasks", []):
                code = task.get("code") or task.get("task_code")
                if code:
                    tasks.add(code)
            context["tasks"] = tasks
        return context

    @staticmethod
    def _extract_supplied_plan_mappings(user_prompt: str) -> Optional[Dict[str, Dict[str, set]]]:
        """Read the project-plan task-level mapping tables from the prompt.

        The ``GenerationSpecificationAgent`` embeds the approved project-plan
        snapshot (``Approved Project Plan Snapshot:``) carrying the
        ``requirement_mappings`` (requirement code -> milestone/epic/task code
        lists) and ``architecture_mappings`` (task code -> component/API/data
        entity code lists) that mirror ``task_requirements``,
        ``task_components``, ``task_apis``, and ``task_data_entities`` in the
        database.

        Returns a mapping keyed by reference kind::

            {
                "requirements": {task_code: set(requirement_codes)},
                "components":   {task_code: set(component_codes)},
                "apis":         {task_code: set(api_codes)},
                "entities":     {task_code: set(entity_codes)},
            }

        or ``None`` when the plan snapshot is missing, malformed, or carries
        neither mapping table (bare/legacy prompts keep the stable defaults).
        """
        if not isinstance(user_prompt, str):
            return None
        plan = MockProvider._parse_json_block(
            user_prompt, "Approved Project Plan Snapshot:\n"
        )
        if not isinstance(plan, dict):
            return None
        requirement_mappings = plan.get("requirement_mappings") or []
        architecture_mappings = plan.get("architecture_mappings") or []
        if (
            not isinstance(requirement_mappings, list)
            or not isinstance(architecture_mappings, list)
        ):
            return None
        if not requirement_mappings and not architecture_mappings:
            return None

        task_requirements: Dict[str, set] = {}
        for entry in requirement_mappings:
            if not isinstance(entry, dict):
                continue
            requirement_code = entry.get("requirement_code")
            task_codes = entry.get("task_codes")
            if not isinstance(requirement_code, str) or not requirement_code:
                continue
            if not isinstance(task_codes, list):
                continue
            for task_code in task_codes:
                if isinstance(task_code, str) and task_code:
                    task_requirements.setdefault(task_code, set()).add(
                        requirement_code
                    )

        component_codes: Dict[str, set] = {}
        api_codes: Dict[str, set] = {}
        entity_codes: Dict[str, set] = {}
        for entry in architecture_mappings:
            if not isinstance(entry, dict):
                continue
            task_code = entry.get("task_code")
            if not isinstance(task_code, str) or not task_code:
                continue
            for category, target in (
                ("component_codes", component_codes),
                ("api_codes", api_codes),
                ("data_entity_codes", entity_codes),
            ):
                codes = entry.get(category) or []
                if not isinstance(codes, list):
                    continue
                for code in codes:
                    if isinstance(code, str) and code:
                        target.setdefault(task_code, set()).add(code)

        return {
            "requirements": task_requirements,
            "components": component_codes,
            "apis": api_codes,
            "entities": entity_codes,
        }

    _REFERENCE_TO_CONTEXT_CATEGORY = (
        ("requirement_codes", "requirements"),
        ("architecture_component_codes", "components"),
        ("architecture_api_codes", "apis"),
        ("architecture_data_entity_codes", "entities"),
        ("task_codes", "tasks"),
    )

    @staticmethod
    def _remap_codes(codes: Any, real_codes: set) -> Any:
        """Deterministically rewrite ``codes`` so every entry exists in the
        context. Codes already present are kept; absent codes are replaced by
        the sorted context codes by list index (stable across calls). Empty
        contexts leave the list untouched as a deterministic fallback."""
        if not isinstance(codes, list) or not real_codes:
            return codes
        real_list = sorted(real_codes)
        return [
            code if code in real_codes else real_list[i % len(real_list)]
            for i, code in enumerate(codes)
        ]

    @staticmethod
    def _rewrite_code_references(
        mock_data: Dict[str, Any],
        context: Dict[str, set],
    ) -> None:
        """Rewrite every traceability reference so it points at codes present
        in the supplied generation context (no hardcoded identifiers)."""
        nodes = [mock_data]
        nodes.extend(mock_data.get("modules", []) or [])
        nodes.extend(mock_data.get("artifacts", []) or [])
        for node in nodes:
            traceability = node.get("traceability")
            if not isinstance(traceability, dict):
                continue
            for ref_key, category in MockProvider._REFERENCE_TO_CONTEXT_CATEGORY:
                if category in context and ref_key in traceability:
                    traceability[ref_key] = MockProvider._remap_codes(
                        traceability[ref_key], context[category]
                    )
        plan_provenance = mock_data.get("project_plan_provenance")
        if (
            isinstance(plan_provenance, dict)
            and isinstance(plan_provenance.get("task_codes"), list)
            and "tasks" in context
        ):
            plan_provenance["task_codes"] = MockProvider._remap_codes(
                plan_provenance["task_codes"], context["tasks"]
            )

    @staticmethod
    def _apply_plan_mapping_traceability(
        mock_data: Dict[str, Any],
        mappings: Dict[str, Dict[str, set]],
    ) -> None:
        """Derive module/artifact traceability from the approved plan tables.

        The approved project plan is the authoritative task-level traceability
        source. Every generated module/artifact that references task codes gets
        its requirement/component/API/data-entity reference lists replaced by
        the deterministic union of the codes linked to each referenced task in
        the supplied ``requirement_mappings``/``architecture_mappings``.

        ``mappings`` is the output of ``_extract_supplied_plan_mappings``. A
        referenced task with no mapping contributes nothing (e.g. an unmapped
        task keeps empty reference lists); no arbitrary project-wide codes are
        introduced merely because they exist in the context. Task references
        themselves are left untouched. Nodes without ``traceability`` or with
        an empty ``task_codes`` list are skipped.
        """
        category_keys = (
            ("requirements", "requirement_codes"),
            ("components", "architecture_component_codes"),
            ("apis", "architecture_api_codes"),
            ("entities", "architecture_data_entity_codes"),
        )
        nodes = list(mock_data.get("modules", []) or [])
        nodes.extend(mock_data.get("artifacts", []) or [])
        for node in nodes:
            traceability = node.get("traceability")
            if not isinstance(traceability, dict):
                continue
            task_codes = traceability.get("task_codes")
            if not isinstance(task_codes, list) or not task_codes:
                continue
            referenced_tasks = [
                code for code in task_codes if isinstance(code, str) and code
            ]
            if not referenced_tasks:
                continue
            for source_key, target_key in category_keys:
                linked: set = set()
                for task_code in referenced_tasks:
                    linked.update(mappings.get(source_key, {}).get(task_code, set()))
                traceability[target_key] = sorted(linked)

    @staticmethod
    def _normalize_instruction(instruction: str) -> str:
        """Collapse whitespace and bound the instruction marker length."""
        return " ".join(instruction.split())[:160]

    @staticmethod
    def _extract_refinement_context(user_prompt: str) -> Dict[str, Any]:
        marker = "\n\nExisting Source Architecture (refinement base):\n"
        if marker not in user_prompt:
            return {}
        rest = user_prompt.split(marker, 1)[1]
        instruction_marker = "\n\nRefinement Instruction:\n"
        if instruction_marker in rest:
            source_json, instruction = rest.split(instruction_marker, 1)
        else:
            source_json, instruction = rest, ""
        try:
            source_architecture = json.loads(source_json)
        except ValueError:
            source_architecture = {}
        return {
            "source_architecture": source_architecture,
            "refinement_instruction": instruction.strip(),
        }

    @staticmethod
    def _extract_approved_requirements(user_prompt: str) -> list:
        """Decode the approved-requirements JSON list embedded in the agent's
        refinement prompt (``Approved Source Requirements:``), or ``[]`` when the
        block is missing or malformed."""
        marker = "\n\nApproved Source Requirements:\n"
        if marker not in user_prompt:
            return []
        rest = user_prompt.split(marker, 1)[1]
        end_marker = "\n\nRelevant System Actors:\n"
        raw = rest.split(end_marker, 1)[0] if end_marker in rest else rest
        try:
            parsed = json.loads(raw)
        except ValueError:
            return []
        return parsed if isinstance(parsed, list) else []

    @staticmethod
    def _extract_approved_requirement_codes(user_prompt: str) -> set:
        marker = "\n\nApproved Source Requirements:\n"
        if marker not in user_prompt:
            return set()
        rest = user_prompt.split(marker, 1)[1]
        end_marker = "\n\nRelevant System Actors:\n"
        req_json = rest.split(end_marker, 1)[0] if end_marker in rest else rest
        try:
            reqs = json.loads(req_json)
        except ValueError:
            return set()
        return {r.get("requirement_code") for r in reqs if r.get("requirement_code")}

    def _planning_response(self, user_prompt: str) -> Any:
        """Deterministic project-planning response computed from the supplied
        approved requirements and approved architecture snapshots, or ``None``
        when the prompt does not carry a real planning context (so the legacy
        literal plan is used unchanged for bare prompts)."""
        ctx = MockProvider._extract_planning_context(user_prompt)
        requirements = ctx.get("requirements")
        architecture = ctx.get("architecture")
        if not requirements or not architecture:
            return None
        return self._build_planning_plan(
            requirements, architecture, ctx.get("project_name", "")
        )

    @staticmethod
    def _extract_planning_context(user_prompt: str) -> Dict[str, Any]:
        """Read the project name and the approved requirements/architecture
        snapshots embedded by ``ProjectPlanningAgent``, or an empty dict when
        the markers are missing/malformed."""
        if not isinstance(user_prompt, str):
            return {}
        ctx: Dict[str, Any] = {}
        name_match = re.search(r"Project Name:\s*([^\n]+)", user_prompt)
        if name_match:
            ctx["project_name"] = name_match.group(1).strip()
        requirements = MockProvider._parse_json_block(
            user_prompt, "Approved Requirements Snapshot:\n"
        )
        if isinstance(requirements, list):
            ctx["requirements"] = requirements
        architecture = MockProvider._parse_json_block(
            user_prompt, "Approved Architecture Snapshot:\n"
        )
        if isinstance(architecture, dict):
            ctx["architecture"] = architecture
        return ctx

    def _build_planning_plan(
        self,
        requirements: List[Dict[str, Any]],
        architecture: Dict[str, Any],
        project_name: str,
    ) -> Dict[str, Any]:
        """Construct a deterministic plan whose traceability is derived from the
        actual approved requirement codes and architecture artifact codes the
        prompt supplied. No requirement or architecture code is invented; a
        requirement that matches no topic still gets an explicit verification
        task so every approved requirement is represented."""
        req_codes = [
            r.get("requirement_code")
            for r in requirements
            if r.get("requirement_code")
        ]
        req_task_codes: Dict[str, list] = {}
        for req in requirements:
            code = req.get("requirement_code")
            if not code:
                continue
            topics = self._classify_planning_topics(
                req.get("title") or "", req.get("description") or ""
            )
            task_codes = set()
            for topic in self._PLANNING_REQUIREMENT_TOPIC_ORDER:
                if topic not in topics:
                    continue
                task_codes.update(self._PLANNING_REQUIREMENT_TASK_RULES[topic])
            if not task_codes:
                task_codes = {"TASK-007"}
            req_task_codes[code] = sorted(task_codes, key=MockProvider._code_rank)

        milestones = [
            {
                "code": "M-001",
                "name": "Foundation & Infrastructure",
                "description": (
                    "Establish the project skeleton, database schemas, and the "
                    "authentication/authorization foundation."
                ),
                "order_index": 1,
            },
            {
                "code": "M-002",
                "name": "Core Feature Implementation",
                "description": (
                    "Implement the approved emergency workflows, dispatch "
                    "capabilities, and their end-to-end verification."
                ),
                "order_index": 2,
            },
        ]
        epics = [
            {
                "code": "EPIC-001",
                "name": "Project Infrastructure Setup",
                "description": (
                    "Database, authentication, and authorization scaffolding "
                    "required by the approved architecture."
                ),
                "priority": "CRITICAL",
                "milestone_code": "M-001",
                "order_index": 1,
            },
            {
                "code": "EPIC-002",
                "name": "Emergency Workflow Implementation",
                "description": (
                    "End-to-end emergency submission, alerting, dispatch, and "
                    "verification derived from the approved architecture."
                ),
                "priority": "HIGH",
                "milestone_code": "M-002",
                "order_index": 2,
            },
        ]

        task_codes = [task["code"] for task in self._PLANNING_TASK_CATALOG]
        task_codes_set = set(task_codes)
        tasks = [
            {
                "code": task["code"],
                "title": task["title"],
                "description": task["description"],
                "task_type": task["task_type"],
                "priority": task["priority"],
                "epic_code": task["epic_code"],
                "parent_task_code": None,
                "estimated_effort": task["estimated_effort"],
                "effort_unit": "HOURS",
                "order_index": task["order_index"],
            }
            for task in self._PLANNING_TASK_CATALOG
        ]

        dependencies = sorted(
            (dict(d) for d in self._PLANNING_DEPENDENCIES),
            key=lambda d: (d["successor_task_code"], d["predecessor_task_code"]),
        )

        requirement_mappings = []
        epic_milestone = {epic["code"]: epic["milestone_code"] for epic in epics}
        for code in req_codes:
            mapped_tasks = req_task_codes.get(code, ["TASK-007"])
            mapped_milestones = sorted({
                epic_milestone[task["epic_code"]]
                for task in self._PLANNING_TASK_CATALOG
                if task["code"] in set(mapped_tasks)
            })
            mapped_epics = sorted({
                task["epic_code"]
                for task in self._PLANNING_TASK_CATALOG
                if task["code"] in set(mapped_tasks)
            })
            requirement_mappings.append({
                "requirement_code": code,
                "milestone_codes": mapped_milestones,
                "epic_codes": mapped_epics,
                "task_codes": mapped_tasks,
            })

        architecture_mappings = []
        for task in self._PLANNING_TASK_CATALOG:
            component_codes, api_codes, entity_codes = self._task_arch_refs(
                task, req_task_codes, architecture
            )
            if component_codes or api_codes or entity_codes:
                architecture_mappings.append({
                    "task_code": task["code"],
                    "component_codes": component_codes,
                    "api_codes": api_codes,
                    "data_entity_codes": entity_codes,
                })

        if project_name:
            plan_title = f"{project_name} Implementation Plan v1"
            plan_summary = (
                f"A structured implementation plan for {project_name} covering the "
                "approved requirements and approved architecture."
            )
        else:
            plan_title = "Project Implementation Plan v1"
            plan_summary = (
                "A structured implementation plan covering the approved "
                "requirements and approved architecture."
            )

        return {
            "plan_title": plan_title,
            "plan_summary": plan_summary,
            "milestones": milestones,
            "epics": epics,
            "tasks": tasks,
            "dependencies": dependencies,
            "requirement_mappings": requirement_mappings,
            "architecture_mappings": architecture_mappings,
            "assumptions": [
                "The approved architecture snapshot is the implementation source of truth.",
                "Every approved requirement is represented by an implementation or verification task.",
            ],
            "risks": [
                "Scope is defined by the approved requirements; new requirements require a plan update.",
                "Traceability correctness depends on the approved requirement and architecture snapshots supplied to the planner.",
            ],
            "ambiguities": [
                "Effort estimates are approximate and must not be treated as deadlines.",
            ],
            "_metadata": {
                "model_provider": "mock",
                "model_name": "mock-model",
                "latency_ms": 50,
                "input_tokens": 300,
                "output_tokens": 600,
                "total_tokens": 900,
            },
        }

    @staticmethod
    def _task_arch_refs(
        task: Dict[str, Any],
        req_task_codes: Dict[str, list],
        architecture: Dict[str, Any],
    ) -> tuple:
        """Derive the architecture artifact codes a task should trace to.

        Primary source is the architecture snapshot's own requirement mappings
        restricted to the requirement codes this task serves; empty kinds are
        topped up by matching approved artifact names against the task's topic
        markers. The synthetic end-to-end verification task (TASK-007) uses
        name-marker selection only so it references a representative subset
        instead of the whole snapshot. Every returned code exists in the
        supplied snapshot by construction.
        """
        code = task["code"]
        req_codes_for_task = {
            req_code
            for req_code, task_codes in req_task_codes.items()
            if code in task_codes
        }
        kind_sets = MockProvider._architecture_kind_code_sets(architecture)
        component_codes: set = set()
        api_codes: set = set()
        entity_codes: set = set()

        if code != "TASK-007":
            for mapping in architecture.get("requirement_mappings", []):
                if mapping.get("requirement_code") not in req_codes_for_task:
                    continue
                artifact_code = mapping.get("artifact_code")
                if artifact_code in kind_sets["components"]:
                    component_codes.add(artifact_code)
                elif artifact_code in kind_sets["apis"]:
                    api_codes.add(artifact_code)
                elif artifact_code in kind_sets["data_entities"]:
                    entity_codes.add(artifact_code)

        if not component_codes:
            component_codes.update(MockProvider._match_topic_artifacts(
                architecture, "components", task.get("fallback_topics", ())
            ))
        if not api_codes:
            api_codes.update(MockProvider._match_topic_artifacts(
                architecture, "apis", task.get("fallback_topics", ())
            ))
        if not entity_codes:
            entity_codes.update(MockProvider._match_topic_artifacts(
                architecture, "data_entities", task.get("fallback_topics", ())
            ))

        if code == "TASK-001":
            entity_codes.update(kind_sets["data_entities"])

        return sorted(component_codes), sorted(api_codes), sorted(entity_codes)

    @staticmethod
    def _architecture_kind_code_sets(architecture: Dict[str, Any]) -> Dict[str, set]:
        return {
            "components": {
                a.get("component_code")
                for a in architecture.get("components", [])
                if a.get("component_code")
            },
            "apis": {
                a.get("api_code")
                for a in architecture.get("apis", [])
                if a.get("api_code")
            },
            "data_entities": {
                a.get("entity_code")
                for a in architecture.get("data_entities", [])
                if a.get("entity_code")
            },
        }

    @staticmethod
    def _match_topic_artifacts(
        architecture: Dict[str, Any],
        kind: str,
        topics,
    ) -> set:
        """Return the codes of ``kind`` artifacts whose name/title carries one of
        the topic markers, in deterministic (sorted-by-code) order."""
        if not topics:
            return set()
        code_key = MockProvider._KIND_CODES[kind]
        matched = set()
        for topic in topics:
            markers = MockProvider._TOPIC_NAME_MARKERS.get(topic, ())
            if not markers:
                continue
            for artifact in architecture.get(kind, []):
                name = artifact.get("name") or artifact.get("title")
                code = artifact.get(code_key)
                if not name or not code:
                    continue
                lowered = (name or "").lower()
                if any(marker in lowered for marker in markers):
                    matched.add(code)
        return matched

    @staticmethod
    def _code_rank(code: str) -> int:
        digits = re.findall(r"\d+", code or "")
        return int(digits[-1]) if digits else 0

    def _invalid_generation_response(self) -> Any:
        """Deterministic GenerationSpecification payloads for failure modes.

        Returns a fresh dict per call (constructed from static literal data)
        so repeated invocations never share mutable state and always yield the
        same logical value.
        """
        if self.mode == "INVALID_JSON":
            return "this is not valid json"

        if self.mode == "INVALID_SCHEMA":
            return {"schema_version": "1.0"}

        if self.mode == "INVALID_ARTIFACT_REFERENCE":
            return {
                **self._valid_generation_response(),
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

        if self.mode == "DUPLICATE_ARTIFACT_PATH":
            return {
                **self._valid_generation_response(),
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

        if self.mode == "CIRCULAR_DEPENDENCY":
            return {
                **self._valid_generation_response(),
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

        if self.mode == "FABRICATED_REFERENCE":
            return {
                **self._valid_generation_response(),
                "traceability": {
                    "requirement_codes": ["FR-001", "FR-999"],
                    "architecture_component_codes": ["CMP-001"],
                    "architecture_api_codes": ["API-001"],
                    "architecture_data_entity_codes": ["ENT-001"],
                    "task_codes": ["TASK-001", "TASK-999"],
                },
            }

        if self.mode == "WRONG_TEMPLATE":
            return {
                **self._valid_generation_response(),
                "template_provenance": {
                    "template_code": "wrong-template-code",
                    "template_version": "9.9",
                },
            }

        if self.mode == "WRONG_PROFILE":
            return {
                **self._valid_generation_response(),
                "technology_profile_provenance": {
                    "technology_profile_code": "wrong-profile-code",
                    "technology_profile_version": "9.9",
                },
            }

        raise RuntimeError(f"Unhandled MockProvider mode: {self.mode}.")

    @staticmethod
    def _valid_generation_response() -> Dict[str, Any]:
        """Static literal GenerationSpecification payload (never mutated)."""
        return {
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
                    "code": "app_config",
                    "path": "core/config/settings.py",
                    "artifact_type": "CONFIGURATION",
                    "description": "Application configuration settings.",
                    "module_code": "core",
                    "language": "python",
                    "purpose": "Centralizes application configuration.",
                },
                {
                    "code": "validation_api",
                    "path": "core/api/validation.py",
                    "artifact_type": "API",
                    "description": "HTTP routes for requirement validation.",
                    "module_code": "core",
                    "language": "python",
                    "purpose": "Exposes the validation endpoint.",
                    "dependencies": [
                        {
                            "source_artifact_code": "validation_api",
                            "target_artifact_code": "validation_service",
                            "dependency_type": "IMPORT",
                            "description": "Routes delegate to the validation service.",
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
                    "dependencies": [
                        {
                            "source_artifact_code": "validation_model",
                            "target_artifact_code": "requirement_model",
                            "dependency_type": "IMPORT",
                            "description": "Validation model references the requirement model.",
                        },
                    ],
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
                    "code": "api_tests",
                    "path": "tests/test_api.py",
                    "artifact_type": "TEST",
                    "description": "API behavior tests.",
                    "module_code": "core",
                    "language": "python",
                    "purpose": "Validates the HTTP API surface.",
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
