import json
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from ai_engine.agents.base import BaseAgent, AgentIdentity
from ai_engine.providers.base import LLMProvider

# =====================================================================
# 1. Pydantic Output Contracts for LLM Structure
# =====================================================================

class AIActor(BaseModel):
    name: str = Field(..., description="Name of the actor (e.g. Citizen, Incident Coordinator)")
    description: str = Field(..., description="Role and interaction details of the actor")
    actor_type: str = Field(..., description="Must be one of: HUMAN, ORGANIZATION, SYSTEM, EXTERNAL_SERVICE")

class AIRequirement(BaseModel):
    requirement_code: str = Field(..., description="Code identifier (e.g. FR-001, NFR-001, CON-001)")
    title: str = Field(..., description="Short descriptive title")
    description: str = Field(..., description="Detailed testable requirement description")
    requirement_type: str = Field(..., description="Must be one of: FUNCTIONAL, NON_FUNCTIONAL, CONSTRAINT")
    priority: str = Field(..., description="Must be one of: LOW, MEDIUM, HIGH, CRITICAL")

class AIUserStory(BaseModel):
    story_code: str = Field(..., description="Code identifier (e.g. US-001)")
    title: str = Field(..., description="Short story header")
    story: str = Field(..., description="Core narrative in format: As a..., I want to..., so that...")
    priority: str = Field(..., description="Must be one of: LOW, MEDIUM, HIGH, CRITICAL")
    related_requirement_code: Optional[str] = Field(None, description="The requirement_code this story traces to")
    acceptance_criteria: List[str] = Field(..., description="List of Given-When-Then criteria statements")

class AIUseCase(BaseModel):
    use_case_code: str = Field(..., description="Code identifier (e.g. UC-001)")
    title: str = Field(..., description="Short use case title")
    description: str = Field(..., description="Step-by-step description of the execution flow")
    actor_name: str = Field(..., description="Name of the participating ProjectActor")
    priority: str = Field(..., description="Must be one of: LOW, MEDIUM, HIGH, CRITICAL")
    related_requirement_codes: List[str] = Field(..., description="Requirement codes that support this use case")

class RequirementAnalysisResult(BaseModel):
    actors: List[AIActor] = Field(..., description="Identified actors interacting with the system")
    functional_requirements: List[AIRequirement] = Field(..., description="Explicit system capabilities")
    non_functional_requirements: List[AIRequirement] = Field(..., description="System performance, security and quality attributes")
    constraints: List[AIRequirement] = Field(..., description="Development boundaries or technical limits")
    use_cases: List[AIUseCase] = Field(..., description="Goal-driven interactions mapping actors to system requirements")
    user_stories: List[AIUserStory] = Field(..., description="User stories explaining capabilities from user persona")
    assumptions: List[str] = Field(..., description="Preconditions or assumptions made during analysis")
    ambiguities: List[str] = Field(..., description="Unclear parts of description flagged for human clarification")
    risks: List[str] = Field(..., description="Identified operational, technical or business risks")

# =====================================================================
# 2. Input Contract
# =====================================================================

class RequirementAnalystInput(BaseModel):
    project_name: str
    project_description: str
    disaster_type: str
    user_request: str

# =====================================================================
# 3. Agent Implementation
# =====================================================================

class RequirementAnalystAgent(BaseAgent[RequirementAnalystInput, RequirementAnalysisResult]):
    """
    RequirementAnalystAgent (version requirement-analyst-v1, prompt v1.0).
    Translates raw project context and prompts into structured requirement JSON schemas.
    """
    def __init__(self, provider: LLMProvider):
        identity = AgentIdentity(
            name="Requirement Analyst Agent",
            role="Requirement Analyst",
            description="Translates raw disaster response prompts into structured, traceable engineering requirements."
        )
        super().__init__(identity)
        self.provider = provider
        self.agent_version = "requirement-analyst-v1"
        self.prompt_version = "1.0"

    async def execute(
        self,
        input_data: RequirementAnalystInput,
        context: Dict[str, Any] = None
    ) -> RequirementAnalysisResult:
        """
        Executes the agent prompt pipeline against the configured LLMProvider.
        """
        system_instruction = (
            "You are a professional software requirements analyst specializing in resilient disaster-response systems.\n"
            "Your objective is to analyze a raw project description and user request, then generate a highly structured set of requirements.\n\n"
            "System Rules:\n"
            "1. Identify actors, functional requirements, non-functional requirements, constraints, use cases, and user stories (with criteria).\n"
            "2. Generate unique codes unique within this project context:\n"
            "   - Functional: FR-001, FR-002, etc.\n"
            "   - Non-Functional: NFR-001, NFR-002, etc.\n"
            "   - Constraints: CON-001, CON-002, etc.\n"
            "   - Use Cases: UC-001, UC-002, etc.\n"
            "   - User Stories: US-001, US-002, etc.\n"
            "3. Do not invent unsupported facts. If information is missing, identify it as an 'ambiguity' or 'assumption' rather than silently guessing.\n"
            "4. Traceability: Link use cases to their participating actor, and use cases/user stories to their supported requirement codes.\n"
            "5. User stories must have nested lists of Given/When/Then acceptance criteria.\n"
            "6. Keep requirements precise and testable. Avoid unnecessary tech-stack pre-selection unless listed under constraints.\n"
            "7. Return ONLY JSON conforming exactly to the requested JSON response schema. Do not prefix or wrap output in markdown codeblocks."
        )

        user_prompt = (
            f"Project Name: {input_data.project_name}\n"
            f"Disaster Type: {input_data.disaster_type}\n"
            f"Project Scope/Description:\n{input_data.project_description}\n\n"
            f"Analysis Directives/User Request:\n{input_data.user_request}\n"
        )

        # Get Pydantic model's raw JSON schema
        response_schema = RequirementAnalysisResult.model_json_schema()

        # Generate structured payload from provider
        raw_result = await self.provider.generate_structured(
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            response_schema=response_schema
        )

        # Extract provider metadata if embedded
        metadata = raw_result.pop("_metadata", None)

        # Parse and validate output using Pydantic
        validated_result = RequirementAnalysisResult.model_validate(raw_result)

        # If metadata was present, inject it for the service layer to process
        if metadata:
            validated_result.__dict__["_metadata"] = metadata

        return validated_result

    async def validate_output(
        self,
        output: RequirementAnalysisResult,
        context: Dict[str, Any] = None
    ) -> bool:
        """
        Validates syntactic compliance and trace rules.
        """
        # Ensure code matches requirement format
        for fr in output.functional_requirements:
            if not fr.requirement_code.startswith("FR-"):
                return False
        for nfr in output.non_functional_requirements:
            if not nfr.requirement_code.startswith("NFR-"):
                return False
        for con in output.constraints:
            if not con.requirement_code.startswith("CON-"):
                return False
        return True

# =====================================================================
# 4. Pydantic Output Contracts for System Architecture & Design
# =====================================================================

class ComponentProposal(BaseModel):
    component_code: str = Field(..., description="Code identifier (e.g. CMP-001)")
    name: str = Field(..., description="Descriptive component name")
    component_type: str = Field(..., description="Must be one of: FRONTEND, BACKEND, SERVICE, DATABASE, CACHE, QUEUE, AI_SERVICE, EXTERNAL_SERVICE, STORAGE, AUTHENTICATION, NOTIFICATION, OTHER")
    description: str = Field(..., description="Detailed description of the component scope")
    responsibilities: List[str] = Field(..., description="List of tasks/responsibilities this component owns")
    technology: str = Field(..., description="Recommended technology stack (e.g. React + TS, FastAPI, PostgreSQL)")

class ComponentRelationshipProposal(BaseModel):
    source_component_code: str = Field(..., description="Component code initiating the relation (e.g. CMP-001)")
    target_component_code: str = Field(..., description="Component code being referenced (e.g. CMP-002)")
    relationship_type: str = Field(..., description="Must be one of: DEPENDS_ON, CALLS, PUBLISHES_TO, SUBSCRIBES_TO, READS_FROM, WRITES_TO, AUTHENTICATES_WITH")
    description: str = Field(..., description="Details of component interface interactions")

class DataEntityProposal(BaseModel):
    entity_code: str = Field(..., description="Code identifier (e.g. ENT-001)")
    name: str = Field(..., description="Name of the data model entity (e.g. EmergencyIncident)")
    description: str = Field(..., description="Purpose and business context of this entity")
    attributes: Dict[str, str] = Field(..., description="Map of attributes to database types (e.g. {'id': 'UUID', 'citizen_id': 'UUID'})")

class ApiProposal(BaseModel):
    api_code: str = Field(..., description="Code identifier (e.g. API-001)")
    name: str = Field(..., description="Name of the API endpoint action")
    method: str = Field(..., description="Must be one of: GET, POST, PUT, PATCH, DELETE")
    path: str = Field(..., description="REST endpoint path starting with '/' (e.g. /api/v1/incidents/sos)")
    description: str = Field(..., description="Short explanation of the API action")
    request_schema: Optional[Dict[str, Any]] = Field(None, description="Optional request payload structure")
    response_schema: Optional[Dict[str, Any]] = Field(None, description="Response payload structure")
    authentication_required: bool = Field(..., description="Whether authentication context is required")

class ArchitectureDecisionProposal(BaseModel):
    decision_code: str = Field(..., description="Code identifier (e.g. ADR-001)")
    title: str = Field(..., description="Short title summarizing the decision")
    context: str = Field(..., description="Background situation driving this decision")
    decision: str = Field(..., description="The chosen architectural approach")
    rationale: str = Field(..., description="Reasons and trade-offs supporting this choice")
    alternatives: str = Field(..., description="Alternative technologies or design routes considered")
    consequences: str = Field(..., description="Downstream impact and architectural consequences")

class RequirementMappingProposal(BaseModel):
    artifact_code: str = Field(..., description="Code of the component, data entity, api, or decision being mapped (e.g. CMP-001, ENT-001)")
    requirement_code: str = Field(..., description="Approved requirement code this mapping satisfies (e.g. FR-001)")

class ArchitectureAnalysisResult(BaseModel):
    architecture_style: str = Field(..., description="Selected style: MODULAR_MONOLITH, LAYERED, MICROSERVICES, EVENT_DRIVEN, SERVERLESS, HYBRID, OTHER")
    architecture_summary: str = Field(..., description="Executive architectural summary explaining components design and style choice")
    components: List[ComponentProposal] = Field(..., description="System components forming the application architecture")
    component_relationships: List[ComponentRelationshipProposal] = Field(..., description="Structural directed relations between components")
    data_entities: List[DataEntityProposal] = Field(..., description="Proposed data model entities mapping database layers")
    apis: List[ApiProposal] = Field(..., description="Proposals for API request/response paths")
    architecture_decisions: List[ArchitectureDecisionProposal] = Field(..., description="System architectural decision records (ADRs)")
    requirement_mappings: List[RequirementMappingProposal] = Field(..., description="Traceability links to approved requirements")
    assumptions: List[str] = Field(..., description="Contextual assumptions made during design")
    risks: List[str] = Field(..., description="Identified technical and operational risks")
    ambiguities: List[str] = Field(..., description="Ambiguous points noted for human verification")

# =====================================================================
# 5. Architecture Analyst Agent Input Contract
# =====================================================================

class ArchitectureAnalystInput(BaseModel):
    project_name: str
    project_description: str
    disaster_type: str
    approved_requirements: List[Dict[str, Any]]
    actors: List[Dict[str, Any]]
    use_cases: List[Dict[str, Any]]
    user_stories: List[Dict[str, Any]]
    user_request: str = ""
    source_architecture: Optional[Dict[str, Any]] = None
    refinement_instruction: Optional[str] = None

# =====================================================================
# 6. Architecture Analyst Agent Implementation
# =====================================================================

class ArchitectureAnalystAgent(BaseAgent[ArchitectureAnalystInput, ArchitectureAnalysisResult]):
    """
    ArchitectureAnalystAgent (version architecture-analyst-v1, prompt v1.0).
    Decomposes approved requirements, actors, and stories into system component contracts and ADRs.
    """
    def __init__(self, provider: LLMProvider):
        identity = AgentIdentity(
            name="Architecture Analyst Agent",
            role="System Architect",
            description="Transforms approved functional/non-functional requirements and use cases into clean component architectures."
        )
        super().__init__(identity)
        self.provider = provider
        self.agent_version = "architecture-analyst-v1"
        self.prompt_version = "1.0"

    async def execute(
        self,
        input_data: ArchitectureAnalystInput,
        context: Dict[str, Any] = None
    ) -> ArchitectureAnalysisResult:
        """
        Executes prompt validation against the LLMProvider.
        """
        system_instruction = (
            "You are an expert software system architect specializing in robust, resilient disaster-response software systems.\n"
            "Your objective is to analyze a project context, approved requirements, actors, and use cases, then propose a complete software architecture.\n\n"
            "System Rules:\n"
            "1. Propose components, component relationships, data entities, APIs, and architectural decisions (ADRs).\n"
            "2. Establish strict traceability: Every proposed component, data entity, API, and decision should map to one or more approved requirement codes (e.g. FR-001, NFR-001) in the mapping list.\n"
            "3. Generate unique codes unique within this architecture context:\n"
            "   - Components: CMP-001, CMP-002, etc.\n"
            "   - Data Entities: ENT-001, ENT-002, etc.\n"
            "   - APIs: API-001, API-002, etc.\n"
            "   - Decisions: ADR-001, ADR-002, etc.\n"
            "4. Choose an architecture style appropriate to the project scale. Explain architectural trade-offs. Do not default to microservices unless explicitly justified by scale.\n"
            "5. APIs must have valid paths starting with '/' and supported HTTP methods.\n"
            "6. Data entities represent design-level schemas (proposed models), not final database implementations. Do not generate code.\n"
            "7. Clearly document assumptions, technical risks, and design ambiguities. Do not silently guess context.\n"
            "8. Return ONLY JSON conforming exactly to the requested JSON response schema. Do not prefix or wrap output in markdown codeblocks."
        )

        if input_data.source_architecture or input_data.refinement_instruction:
            system_instruction += (
                "\n\nRefinement Mode Rules:\n"
                "9. Use the supplied 'Existing Source Architecture (refinement base)' as your starting point and treat it as the base of the result.\n"
                "10. Preserve valid existing architectural decisions unless the refinement instruction explicitly requires changing them.\n"
                "11. Improve or modify the architecture strictly according to the refinement instruction.\n"
                "12. Maintain traceability to approved requirements only. Do not map to any requirement that is not listed in the approved requirements.\n"
                "13. Return the COMPLETE refined architecture (all components, component relationships, data entities, APIs, and decisions), not a partial patch.\n"
                "14. Do not invent or import requirements that are not present in the input context."
            )

        user_prompt = (
            f"Project Name: {input_data.project_name}\n"
            f"Disaster Type: {input_data.disaster_type}\n"
            f"Scope/Description:\n{input_data.project_description}\n\n"
            f"User Prompt/Request:\n{input_data.user_request}\n\n"
            f"Approved Source Requirements:\n{json.dumps(input_data.approved_requirements, indent=2)}\n\n"
            f"Relevant System Actors:\n{json.dumps(input_data.actors, indent=2)}\n\n"
            f"Relevant Use Cases:\n{json.dumps(input_data.use_cases, indent=2)}\n\n"
            f"Relevant User Stories:\n{json.dumps(input_data.user_stories, indent=2)}\n"
        )

        if input_data.source_architecture:
            user_prompt += (
                f"\n\nExisting Source Architecture (refinement base):\n"
                f"{json.dumps(input_data.source_architecture, indent=2)}\n"
            )

        if input_data.refinement_instruction:
            user_prompt += (
                f"\n\nRefinement Instruction:\n{input_data.refinement_instruction}\n"
            )

        response_schema = ArchitectureAnalysisResult.model_json_schema()

        raw_result = await self.provider.generate_structured(
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            response_schema=response_schema
        )

        metadata = raw_result.pop("_metadata", None)
        validated_result = ArchitectureAnalysisResult.model_validate(raw_result)

        if metadata:
            validated_result.__dict__["_metadata"] = metadata

        return validated_result

    async def validate_output(
        self,
        output: ArchitectureAnalysisResult,
        context: Dict[str, Any] = None
    ) -> bool:
        """
        Validates syntactic compliance of architecture codes, paths, and formats.
        """
        for cmp in output.components:
            if not cmp.component_code.startswith("CMP-"):
                return False
        for api in output.apis:
            if not api.api_code.startswith("API-"):
                return False
            if not api.path.startswith("/"):
                return False
        for ent in output.data_entities:
            if not ent.entity_code.startswith("ENT-"):
                return False
        for dec in output.architecture_decisions:
            if not dec.decision_code.startswith("ADR-"):
                return False
        return True


# =====================================================================
# 7. Pydantic Output Contracts for Project Planning & Work Breakdown
# =====================================================================

class MilestoneProposal(BaseModel):
    code: str = Field(..., description="Code identifier (e.g. M-001)")
    name: str = Field(..., description="Name of the milestone phase")
    description: str = Field(..., description="Detailed scope description of the milestone phase")
    order_index: int = Field(..., description="Ordering sequence index")

class EpicProposal(BaseModel):
    code: str = Field(..., description="Code identifier (e.g. EPIC-001)")
    name: str = Field(..., description="Name of the epic")
    description: str = Field(..., description="Scope and outcomes of the epic")
    priority: str = Field(..., description="Must be one of: CRITICAL, HIGH, MEDIUM, LOW")
    milestone_code: str = Field(..., description="The milestone_code this epic belongs to")
    order_index: int = Field(..., description="Sequence index")

class TaskProposal(BaseModel):
    code: str = Field(..., description="Code identifier (e.g. TASK-001)")
    title: str = Field(..., description="Short descriptive title of the task")
    description: str = Field(..., description="Detailed description of implementation tasks")
    task_type: str = Field(..., description="Must be one of: FEATURE, BACKEND, FRONTEND, DATABASE, API, AI, TESTING, DOCUMENTATION, DEVOPS, SECURITY, INTEGRATION, RESEARCH, OTHER")
    priority: str = Field(..., description="Must be one of: CRITICAL, HIGH, MEDIUM, LOW")
    epic_code: str = Field(..., description="The epic_code this task belongs to")
    parent_task_code: Optional[str] = Field(None, description="Optional parent_task_code for hierarchical subtasks")
    estimated_effort: float = Field(..., description="Estimated effort quantity")
    effort_unit: str = Field(..., description="Must be one of: HOURS, DAYS, STORY_POINTS")
    order_index: int = Field(..., description="Sequence index")

class TaskDependencyProposal(BaseModel):
    predecessor_task_code: str = Field(..., description="The task code that blocks or precedes the target task")
    successor_task_code: str = Field(..., description="The task code that depends on the predecessor")
    dependency_type: str = Field(..., description="Must be one of: BLOCKS, DEPENDS_ON, RELATED_TO")
    description: str = Field(..., description="Short explanation of why the dependency exists")

class RequirementMappingProposal(BaseModel):
    requirement_code: str = Field(..., description="Approved requirement code supplied in input")
    milestone_codes: List[str] = Field(default=[], description="Milestone codes mapping to this requirement")
    epic_codes: List[str] = Field(default=[], description="Epic codes mapping to this requirement")
    task_codes: List[str] = Field(default=[], description="Task codes mapping to this requirement")

class ArchitectureMappingProposal(BaseModel):
    task_code: str = Field(..., description="The task code mapping to the architecture components")
    component_codes: List[str] = Field(default=[], description="Architecture component codes mapped")
    api_codes: List[str] = Field(default=[], description="Architecture API codes mapped")
    data_entity_codes: List[str] = Field(default=[], description="Architecture data entity codes mapped")

class ProjectPlanningResult(BaseModel):
    plan_title: str = Field(..., description="Title of the project implementation plan")
    plan_summary: str = Field(..., description="High-level executive summary of the project plan")
    milestones: List[MilestoneProposal] = Field(..., description="Logical delivery milestones")
    epics: List[EpicProposal] = Field(..., description="Work epics")
    tasks: List[TaskProposal] = Field(..., description="Granular implementation tasks")
    dependencies: List[TaskDependencyProposal] = Field(..., description="Task dependency constraints")
    requirement_mappings: List[RequirementMappingProposal] = Field(..., description="Traceability links to approved requirements")
    architecture_mappings: List[ArchitectureMappingProposal] = Field(..., description="Traceability links to approved architecture artifacts")
    assumptions: List[str] = Field(..., description="Contextual planning assumptions")
    risks: List[str] = Field(..., description="Identified project delivery risks")
    ambiguities: List[str] = Field(..., description="Ambiguous points noted for human review")

# =====================================================================
# 8. Project Planner Agent Input Contract
# =====================================================================

class ProjectPlanningInput(BaseModel):
    project_name: str
    project_description: str
    disaster_type: str
    approved_requirements: List[Dict[str, Any]]
    approved_architecture: Dict[str, Any]
    user_request: str = ""

# =====================================================================
# 9. Project Planner Agent Implementation
# =====================================================================

class ProjectPlanningAgent(BaseAgent[ProjectPlanningInput, ProjectPlanningResult]):
    """
    ProjectPlanningAgent (version project-planner-v1, prompt v1.0).
    Transforms approved requirements and architecture structures into an implementation plan.
    """
    def __init__(self, provider: LLMProvider):
        identity = AgentIdentity(
            name="Project Planner Agent",
            role="Project Planner",
            description="Transforms approved requirements and architectures into a structured project plan with milestones and task dependencies."
        )
        super().__init__(identity)
        self.provider = provider
        self.agent_version = "project-planner-v1"
        self.prompt_version = "1.0"

    async def execute(
        self,
        input_data: ProjectPlanningInput,
        context: Dict[str, Any] = None
    ) -> ProjectPlanningResult:
        """
        Executes the agent prompt pipeline against the configured LLMProvider.
        """
        system_instruction = (
            "You are a senior software project planner specializing in disaster-response systems.\n"
            "Your objective is to transform approved requirements and approved system architecture into an actionable, structured project plan.\n\n"
            "System Rules:\n"
            "1. Output milestones, epics, tasks (with parent/subtask relations if appropriate), task dependencies, requirement mappings, and architecture mappings.\n"
            "2. Enforce structural prefixes:\n"
            "   - Milestones: M-001, M-002, etc.\n"
            "   - Epics: EPIC-001, EPIC-002, etc.\n"
            "   - Tasks: TASK-001, TASK-002, etc.\n"
            "3. Treat approved requirements as authoritative. Do not invent requirements that are not present in the input context.\n"
            "4. Treat approved architecture as authoritative. Do not invent architecture components, APIs, or entities.\n"
            "5. Establish complete traceability mappings between plan tasks, approved requirements, and approved architecture artifacts.\n"
            "6. Tasks must represent concrete, implementation-oriented units. Avoid excessive task fragmentation.\n"
            "7. Estimates must be approximate (e.g. in hours, days, or story points). Avoid fabricated deadlines.\n"
            "8. Identify assumptions, risks and ambiguities.\n"
            "9. Do NOT generate source code.\n"
            "10. Return ONLY JSON conforming exactly to the requested JSON response schema. Do not prefix or wrap output in markdown codeblocks."
        )

        user_prompt = (
            f"Project Name: {input_data.project_name}\n"
            f"Disaster Type: {input_data.disaster_type}\n"
            f"Scope/Description:\n{input_data.project_description}\n\n"
            f"User Directives:\n{input_data.user_request}\n\n"
            f"Approved Requirements Snapshot:\n{json.dumps(input_data.approved_requirements, indent=2)}\n\n"
            f"Approved Architecture Snapshot:\n{json.dumps(input_data.approved_architecture, indent=2)}\n"
        )

        response_schema = ProjectPlanningResult.model_json_schema()

        raw_result = await self.provider.generate_structured(
            system_instruction=system_instruction,
            user_prompt=user_prompt,
            response_schema=response_schema
        )

        metadata = raw_result.pop("_metadata", None)
        validated_result = ProjectPlanningResult.model_validate(raw_result)

        if metadata:
            validated_result.__dict__["_metadata"] = metadata

        return validated_result

    async def validate_output(
        self,
        output: ProjectPlanningResult,
        context: Dict[str, Any] = None
    ) -> bool:
        """
        Validates syntactic compliance of codes, formats, and structural references.
        """
        # Validate milestone formats and uniqueness
        milestone_codes = []
        for m in output.milestones:
            if not m.code.startswith("M-"):
                return False
            milestone_codes.append(m.code)
        if len(milestone_codes) != len(set(milestone_codes)):
            return False
        m_set = set(milestone_codes)

        # Validate epic formats, priorities, and uniqueness
        epic_codes = []
        for e in output.epics:
            if not e.code.startswith("EPIC-"):
                return False
            if e.priority not in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
                return False
            if e.milestone_code not in m_set:
                return False
            epic_codes.append(e.code)
        if len(epic_codes) != len(set(epic_codes)):
            return False
        e_set = set(epic_codes)

        # Validate task formats, priority, task_type, effort_unit, epic references, and uniqueness
        task_codes = []
        for t in output.tasks:
            if not t.code.startswith("TASK-"):
                return False
            if t.priority not in ("CRITICAL", "HIGH", "MEDIUM", "LOW"):
                return False
            if t.task_type not in (
                "FEATURE", "BACKEND", "FRONTEND", "DATABASE", "API", "AI",
                "TESTING", "DOCUMENTATION", "DEVOPS", "SECURITY", "INTEGRATION",
                "RESEARCH", "OTHER"
            ):
                return False
            if t.effort_unit not in ("HOURS", "DAYS", "STORY_POINTS"):
                return False
            if t.epic_code not in e_set:
                return False
            task_codes.add(t.code) if hasattr(task_codes, "add") else task_codes.append(t.code)
        if len(task_codes) != len(set(task_codes)):
            return False
        t_set = set(task_codes)

        # Validate parent task references and self-parenting
        for t in output.tasks:
            if t.parent_task_code:
                if t.parent_task_code not in t_set:
                    return False
                if t.parent_task_code == t.code:
                    return False

        # Validate dependency references, types, self-dependency
        for d in output.dependencies:
            if d.predecessor_task_code not in t_set or d.successor_task_code not in t_set:
                return False
            if d.predecessor_task_code == d.successor_task_code:
                return False
            if d.dependency_type not in ("BLOCKS", "DEPENDS_ON", "RELATED_TO"):
                return False

        # Validate requirement mapping references
        context = context or {}
        supplied_req_codes = set(context.get("requirement_codes", []))
        for r_map in output.requirement_mappings:
            if supplied_req_codes and r_map.requirement_code not in supplied_req_codes:
                return False
            for m_code in r_map.milestone_codes:
                if m_code not in m_set:
                    return False
            for e_code in r_map.epic_codes:
                if e_code not in e_set:
                    return False
            for t_code in r_map.task_codes:
                if t_code not in t_set:
                    return False

        # Validate architecture mapping references
        supplied_arch_codes = set(context.get("architecture_codes", []))
        for a_map in output.architecture_mappings:
            if a_map.task_code not in t_set:
                return False
            if supplied_arch_codes:
                for c_code in a_map.component_codes:
                    if c_code not in supplied_arch_codes:
                        return False
                for api_code in a_map.api_codes:
                    if api_code not in supplied_arch_codes:
                        return False
                for ent_code in a_map.data_entity_codes:
                    if ent_code not in supplied_arch_codes:
                        return False

        return True
