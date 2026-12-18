"""
Focused hermetic MockProvider architecture-refinement tests.

Verifies that ``MockProvider._refine_architecture_response`` actually applies
an expansion refinement instruction instead of returning the base architecture
unchanged:

   A. An expansion instruction produces a materially different architecture.
   B. Original valid artifacts and their approved mappings are preserved.
   C. Traceability improves and references use only supplied codes.
   D. The transformation is deterministic across repeated identical calls.
   E. Non-expansion instructions keep the legacy preserve-in-place behavior.
   F. The transformation is generic across project/requirement code sets.
   G. The refinement instruction influences which artifacts are added.

No database, filesystem, network, or filesystem access.
"""
import asyncio
import uuid

import pytest

from ai_engine.agents.agents import ArchitectureAnalystAgent, ArchitectureAnalystInput
from ai_engine.providers.mock import MockProvider

pytestmark = pytest.mark.hermetic

ACCEPTANCE_INSTRUCTION = (
    "Expand the architecture to provide complete traceability to all approved "
    "requirements. Ensure every approved functional and non-functional "
    "requirement is mapped to appropriate architecture components, APIs, and "
    "data models where applicable. Add missing components, APIs, data entities, "
    "and architectural decisions needed to support incident information "
    "management, emergency alerts, status tracking, authorization/project "
    "permissions, SOS submission, dispatch coordination, and SOS latency "
    "requirements. Preserve the existing valid architecture elements and "
    "produce a complete, internally consistent architecture suitable for "
    "approval."
)


def _acceptance_approved():
    """Approved requirements matching the manual acceptance scenario."""
    return [
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "FR-001",
            "title": "Citizen SOS Submission",
            "description": (
                "Allows users to submit distress alerts containing coordinates, "
                "phone number, and situation details."
            ),
            "requirement_type": "FUNCTIONAL",
            "priority": "CRITICAL",
        },
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "FR-002",
            "title": "Incident Dispatch Dashboard",
            "description": (
                "Provides rescue coordinators with a real-time table of active "
                "alerts for agency dispatch."
            ),
            "requirement_type": "FUNCTIONAL",
            "priority": "HIGH",
        },
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "NFR-001",
            "title": "SOS Transmission Latency",
            "description": (
                "SOS reports must be broadcast and visualised on dispatcher "
                "screens in less than 2 seconds."
            ),
            "requirement_type": "NON_FUNCTIONAL",
            "priority": "HIGH",
        },
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "CON-001",
            "title": "PostgreSQL 15 Local Storage",
            "description": (
                "The persistent storage engine must utilize PostgreSQL 15-alpine "
                "conformant tables."
            ),
            "requirement_type": "CONSTRAINT",
            "priority": "MEDIUM",
        },
    ]


def _acceptance_source():
    """Architecture v1 snapshot equivalent (3 components, 1 API, 1 entity,
    1 decision, only FR-001 mapped -> ~25% of four approved reqs)."""
    return {
        "architecture_id": str(uuid.uuid4()),
        "version": 1,
        "title": "Architecture Draft v1",
        "description": (
            "A modular monolith architecture containing components for public "
            "SOS broadcast and dispatch centers."
        ),
        "architecture_style": "MODULAR_MONOLITH",
        "status": "DRAFT",
        "source": "AI_GENERATED",
        "components": [
            {
                "component_code": "CMP-001",
                "name": "Citizen Portal",
                "component_type": "FRONTEND",
                "description": "User portal for SOS alert triggers.",
                "responsibilities": ["Citizen auth", "SOS submission"],
                "technology": "React + TS",
                "source": "AI_GENERATED",
            },
            {
                "component_code": "CMP-002",
                "name": "API Gateway",
                "component_type": "BACKEND",
                "description": "Exposes endpoints for incoming client dispatches.",
                "responsibilities": ["Routing API payloads", "CORS validation"],
                "technology": "FastAPI",
                "source": "AI_GENERATED",
            },
            {
                "component_code": "CMP-003",
                "name": "Emergency Service",
                "component_type": "SERVICE",
                "description": "Main business transactions container.",
                "responsibilities": ["Validate coordinates", "Process allocations"],
                "technology": "Python",
                "source": "AI_GENERATED",
            },
        ],
        "component_relationships": [
            {
                "source_component_code": "CMP-001",
                "target_component_code": "CMP-002",
                "relationship_type": "CALLS",
                "description": "Citizen Portal sends SOS posts to API Gateway.",
            },
            {
                "source_component_code": "CMP-002",
                "target_component_code": "CMP-003",
                "relationship_type": "CALLS",
                "description": "API Gateway forwards distress requests to Emergency Service.",
            },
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
                    "longitude": "FLOAT",
                },
                "source": "AI_GENERATED",
            }
        ],
        "apis": [
            {
                "api_code": "API-001",
                "name": "Submit Geolocation SOS",
                "method": "POST",
                "path": "/api/v1/incidents/sos",
                "description": "Main route for mobile citizens to send SOS coordinates.",
                "request_schema": {"latitude": "float", "longitude": "float"},
                "response_schema": {"id": "string", "status": "string"},
                "authentication_required": True,
                "source": "AI_GENERATED",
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
                "consequences": "Simplified database setup, high initial developer velocity.",
                "source": "AI_GENERATED",
            }
        ],
        "requirement_mappings": [
            {"artifact_code": "CMP-001", "requirement_code": "FR-001"},
            {"artifact_code": "CMP-003", "requirement_code": "FR-001"},
            {"artifact_code": "ENT-001", "requirement_code": "FR-001"},
            {"artifact_code": "API-001", "requirement_code": "FR-001"},
            {"artifact_code": "ADR-001", "requirement_code": "FR-001"},
        ],
    }


def _refine(source, approved, instruction, user_request=""):
    """Run the architecture refinement through the agent + MockProvider and
    return the validated result as a dict."""
    provider = MockProvider()
    agent = ArchitectureAnalystAgent(provider)
    inp = ArchitectureAnalystInput(
        project_name="FloodShield",
        project_description="Flood management system",
        disaster_type="flood",
        approved_requirements=[dict(r) for r in approved],
        actors=[],
        use_cases=[],
        user_stories=[],
        user_request=user_request,
        source_architecture=source,
        refinement_instruction=instruction,
    )
    return asyncio.run(agent.execute(inp)).model_dump()


def _artifact_code_sets(result):
    return {
        c["component_code"] for c in result["components"]
    } | {
        e["entity_code"] for e in result["data_entities"]
    } | {
        a["api_code"] for a in result["apis"]
    } | {
        d["decision_code"] for d in result["architecture_decisions"]
    }


def _stripped(artifacts):
    return [{k: v for k, v in a.items() if k != "source"} for a in artifacts]


# ---------------------------------------------------------------------------
# A. Expansion returns a materially different architecture
# ---------------------------------------------------------------------------

def test_expansion_returns_materially_different_architecture():
    source = _acceptance_source()
    result = _refine(source, _acceptance_approved(), ACCEPTANCE_INSTRUCTION)

    # Original artifacts are preserved ...
    assert {"CMP-001", "CMP-002", "CMP-003"} <= {
        c["component_code"] for c in result["components"]
    }
    assert {"ENT-001"} <= {e["entity_code"] for e in result["data_entities"]}
    assert {"API-001"} <= {a["api_code"] for a in result["apis"]}
    assert {"ADR-001"} <= {d["decision_code"] for d in result["architecture_decisions"]}

    # ... and the architecture is materially expanded, not artifact-identical.
    assert len(result["components"]) > 3
    assert len(result["data_entities"]) > 1
    assert len(result["apis"]) > 1
    assert len(result["architecture_decisions"]) > 1

    assert _stripped(result["components"]) != _stripped(source["components"])
    assert result["data_entities"] != source["data_entities"]
    assert result["apis"] != source["apis"]
    assert result["architecture_decisions"] != source["architecture_decisions"]

    # Relationship graph stays internally consistent after expansion.
    component_codes = {c["component_code"] for c in result["components"]}
    for rel in result["component_relationships"]:
        assert rel["source_component_code"] in component_codes
        assert rel["target_component_code"] in component_codes

    assert "Refined per instruction:" in result["architecture_summary"]


# ---------------------------------------------------------------------------
# B. Original valid artifacts and approved mappings are preserved
# ---------------------------------------------------------------------------

def test_expansion_preserves_original_artifacts_and_mappings():
    source = _acceptance_source()
    result = _refine(source, _acceptance_approved(), ACCEPTANCE_INSTRUCTION)

    # Every base artifact survives with its own identifiers.
    src_components = {c["component_code"] for c in source["components"]}
    res_components = {c["component_code"] for c in result["components"]}
    assert src_components <= res_components

    # Every original FR-001 mapping is retained.
    src_maps = {(m["artifact_code"], m["requirement_code"]) for m in source["requirement_mappings"]}
    res_maps = {(m["artifact_code"], m["requirement_code"]) for m in result["requirement_mappings"]}
    assert src_maps <= res_maps
    assert any(m["requirement_code"] == "FR-001" for m in result["requirement_mappings"])


# ---------------------------------------------------------------------------
# C. Traceability improves and references only supplied codes
# ---------------------------------------------------------------------------

def test_expansion_improves_requirement_traceability():
    approved = _acceptance_approved()
    source = _acceptance_source()
    result = _refine(source, approved, ACCEPTANCE_INSTRUCTION)

    source_mapped = {m["requirement_code"] for m in source["requirement_mappings"]}
    refined_mapped = {m["requirement_code"] for m in result["requirement_mappings"]}

    # Coverage emerges from real mappings: all four approved requirements are
    # now traceable (previously only FR-001).
    assert source_mapped == {"FR-001"}
    assert refined_mapped == {"FR-001", "FR-002", "NFR-001", "CON-001"}


def test_expansion_references_only_supplied_codes():
    approved = _acceptance_approved()
    source = _acceptance_source()
    result = _refine(source, approved, ACCEPTANCE_INSTRUCTION)

    supplied_reqs = {r["requirement_code"] for r in approved}
    artifact_codes = _artifact_code_sets(result)

    for mapping in result["requirement_mappings"]:
        assert mapping["requirement_code"] in supplied_reqs
        assert mapping["artifact_code"] in artifact_codes


# ---------------------------------------------------------------------------
# D. Determinism
# ---------------------------------------------------------------------------

def test_expansion_is_deterministic():
    source = _acceptance_source()
    approved = _acceptance_approved()

    first = _refine(source, approved, ACCEPTANCE_INSTRUCTION)
    second = _refine(source, approved, ACCEPTANCE_INSTRUCTION)

    assert first == second

    # Stable code allocation: new artifacts use the next free code in each set.
    assert [c["component_code"] for c in first["components"]] == [
        c["component_code"] for c in second["components"]
    ]


# ---------------------------------------------------------------------------
# E. Non-expansion instructions keep the legacy preserve-in-place behavior
# ---------------------------------------------------------------------------

def test_non_expansion_preserves_base_architecture():
    source = _acceptance_source()
    result = _refine(source, _acceptance_approved(), "Add caching layer")

    assert _stripped(result["components"]) == _stripped(source["components"])
    assert _stripped(result["data_entities"]) == _stripped(source["data_entities"])
    assert _stripped(result["apis"]) == _stripped(source["apis"])
    assert _stripped(result["architecture_decisions"]) == _stripped(source["architecture_decisions"])
    assert result["requirement_mappings"] == source["requirement_mappings"]

    assert "Refined per instruction: Add caching layer" in result["architecture_summary"]


# ---------------------------------------------------------------------------
# F. Generic across project/requirement code sets
# ---------------------------------------------------------------------------

def test_expansion_generic_across_different_requirement_codes():
    approved = [
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "REQ-100",
            "title": "Citizen SOS Submission",
            "description": "Allows users to submit distress alerts with coordinates and contact details.",
            "requirement_type": "FUNCTIONAL",
            "priority": "CRITICAL",
        },
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "REQ-200",
            "title": "Incident Dispatch Dashboard",
            "description": "Provides coordinators with a real-time table of active alerts for dispatch.",
            "requirement_type": "FUNCTIONAL",
            "priority": "HIGH",
        },
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "PERF-1",
            "title": "Submission Latency",
            "description": "Reports must reach dispatcher screens in under 2 seconds.",
            "requirement_type": "NON_FUNCTIONAL",
            "priority": "HIGH",
        },
    ]
    source = _acceptance_source()
    # Base mapping references only REQ-100 (the three approved codes differ
    # from the FR/NFR/CON family entirely).
    source["requirement_mappings"] = [
        {"artifact_code": m["artifact_code"], "requirement_code": "REQ-100"}
        for m in source["requirement_mappings"]
    ]

    result = _refine(source, approved, ACCEPTANCE_INSTRUCTION)

    supplied = {r["requirement_code"] for r in approved}
    mapped = {m["requirement_code"] for m in result["requirement_mappings"]}
    assert mapped == supplied
    assert all(code in supplied for code in mapped)
    assert "REQ-100" in mapped
    assert "REQ-200" in mapped
    assert "PERF-1" in mapped


# ---------------------------------------------------------------------------
# G. The refinement instruction influences the transformation
# ---------------------------------------------------------------------------

def test_instruction_influences_which_artifacts_are_added():
    approved = [
        {
            "id": str(uuid.uuid4()),
            "requirement_code": "NFR-001",
            "title": "SOS Transmission Latency",
            "description": "SOS reports must be broadcast and visualised on dispatcher screens in less than 2 seconds.",
            "requirement_type": "NON_FUNCTIONAL",
            "priority": "HIGH",
        }
    ]
    source = _acceptance_source()

    latency_result = _refine(
        source, approved, "expand the architecture to address latency performance requirements"
    )
    decision_titles = [d["title"] for d in latency_result["architecture_decisions"]]
    assert any("Latency" in title for title in decision_titles)
    assert {m["requirement_code"] for m in latency_result["requirement_mappings"]} == {"NFR-001"}
    # A latency-only instruction must not introduce authorization artifacts.
    assert not any("Authorization" in c["name"] for c in latency_result["components"])

    auth_result = _refine(
        source, approved, "expand the architecture to enforce authorization and project permissions"
    )
    assert any("Authorization" in c["name"] for c in auth_result["components"])

    assert latency_result != auth_result