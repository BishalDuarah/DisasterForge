import uuid
from datetime import datetime
from typing import List, Optional, Any, Dict
from pydantic import BaseModel, Field, ConfigDict, field_validator
from app.schemas.requirement import RequirementResponse

# =====================================================================
# 1. Base Artifact Schemas
# =====================================================================

class ArchitectureComponentResponse(BaseModel):
    id: uuid.UUID
    architecture_id: uuid.UUID
    component_code: str
    name: str
    component_type: str
    description: str
    responsibilities: List[str]
    technology: str
    source: str
    created_at: datetime
    updated_at: datetime
    requirements: List[RequirementResponse] = []

    model_config = ConfigDict(from_attributes=True)

class ArchitectureComponentUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=255)
    component_type: Optional[str] = Field(None, max_length=100)
    description: Optional[str] = Field(None, max_length=1000)
    responsibilities: Optional[List[str]] = None
    technology: Optional[str] = Field(None, max_length=255)

class ComponentRelationshipResponse(BaseModel):
    id: uuid.UUID
    architecture_id: uuid.UUID
    source_component_id: uuid.UUID
    target_component_id: uuid.UUID
    relationship_type: str
    description: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

class ArchitectureDataEntityResponse(BaseModel):
    id: uuid.UUID
    architecture_id: uuid.UUID
    entity_code: str
    name: str
    description: str
    attributes: Dict[str, str]
    source: str
    created_at: datetime
    updated_at: datetime
    requirements: List[RequirementResponse] = []

    model_config = ConfigDict(from_attributes=True)

class ArchitectureApiResponse(BaseModel):
    id: uuid.UUID
    architecture_id: uuid.UUID
    api_code: str
    name: str
    method: str
    path: str
    description: str
    request_schema: Optional[Dict[str, Any]] = None
    response_schema: Optional[Dict[str, Any]] = None
    authentication_required: bool
    source: str
    created_at: datetime
    updated_at: datetime
    requirements: List[RequirementResponse] = []

    model_config = ConfigDict(from_attributes=True)

class ArchitectureDecisionResponse(BaseModel):
    id: uuid.UUID
    architecture_id: uuid.UUID
    decision_code: str
    title: str
    context: str
    decision: str
    rationale: str
    alternatives: str
    consequences: str
    source: str
    created_at: datetime
    updated_at: datetime
    requirements: List[RequirementResponse] = []

    model_config = ConfigDict(from_attributes=True)

# =====================================================================
# 2. Main Architecture Schemas
# =====================================================================

class ArchitectureResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    version: int
    title: str
    description: str
    architecture_style: str
    status: str
    source: str
    created_by: Optional[uuid.UUID] = None
    approved_by: Optional[uuid.UUID] = None
    approved_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    components: List[ArchitectureComponentResponse] = []
    component_relationships: List[ComponentRelationshipResponse] = []
    data_entities: List[ArchitectureDataEntityResponse] = []
    apis: List[ArchitectureApiResponse] = []
    decisions: List[ArchitectureDecisionResponse] = []

    model_config = ConfigDict(from_attributes=True)

class ArchitectureUpdate(BaseModel):
    title: Optional[str] = Field(None, max_length=255)
    description: Optional[str] = Field(None, max_length=2000)
    architecture_style: Optional[str] = Field(None, max_length=100)

# =====================================================================
# 3. Generation Schemas
# =====================================================================

class ArchitectureGenerationResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    architecture_id: Optional[uuid.UUID] = None
    agent_type: str
    agent_version: str
    prompt_version: str
    input_payload: Dict[str, Any]
    approved_requirement_snapshot: List[Dict[str, Any]]
    output_payload: Optional[Dict[str, Any]] = None
    model_provider: str
    model_name: str
    status: str
    latency_ms: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    created_by: Optional[uuid.UUID] = None
    created_at: datetime
    completed_at: Optional[datetime] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class ArchitectureAnalysisRequest(BaseModel):
    user_request: str = Field(..., max_length=2000)

# =====================================================================
# 4. Architecture Refinement Schemas
# =====================================================================

class ArchitectureRefinementRequest(BaseModel):
    base_architecture_id: uuid.UUID = Field(
        ...,
        description="The DRAFT architecture version to use as refinement base."
    )
    refinement_instruction: str = Field(
        ...,
        max_length=2000,
        description="Natural-language instruction guiding the architecture refinement."
    )

    model_config = ConfigDict(extra="forbid")

    @field_validator("refinement_instruction", mode="before")
    @classmethod
    def _strip_refinement_instruction(cls, value: Any) -> Any:
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("refinement_instruction must not be empty.")
        return value

class ArchitectureRefinementResponse(BaseModel):
    generation_id: uuid.UUID
    status: str
    architecture_id: uuid.UUID
    version: int
    architecture_status: str
    source: str
    coverage_percentage: float
    result: Dict[str, Any]
