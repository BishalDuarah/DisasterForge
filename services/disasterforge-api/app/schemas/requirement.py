import uuid
from datetime import datetime
from typing import List, Optional, Any, Dict
from pydantic import BaseModel, Field, ConfigDict

# =====================================================================
# 1. Acceptance Criteria Schemas
# =====================================================================

class AcceptanceCriterionBase(BaseModel):
    criterion: str = Field(..., max_length=1000)
    order_index: int

class AcceptanceCriterionCreate(AcceptanceCriterionBase):
    pass

class AcceptanceCriterionResponse(AcceptanceCriterionBase):
    id: uuid.UUID
    user_story_id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# =====================================================================
# 2. User Story Schemas
# =====================================================================

class UserStoryBase(BaseModel):
    story_code: str = Field(..., max_length=50)
    title: str = Field(..., max_length=255)
    story: str = Field(..., max_length=1000)
    priority: str = Field(..., pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")
    status: str = Field("DRAFT", pattern="^(DRAFT|IN_REVIEW|APPROVED|REJECTED)$")

class UserStoryCreate(UserStoryBase):
    requirement_id: Optional[uuid.UUID] = None
    acceptance_criteria: List[str] = []

class UserStoryResponse(UserStoryBase):
    id: uuid.UUID
    project_id: uuid.UUID
    requirement_id: Optional[uuid.UUID] = None
    acceptance_criteria: List[AcceptanceCriterionResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# =====================================================================
# 3. Requirement Schemas
# =====================================================================

class RequirementBase(BaseModel):
    requirement_code: str = Field(..., max_length=50)
    title: str = Field(..., max_length=255)
    description: str = Field(..., max_length=2000)
    requirement_type: str = Field(..., pattern="^(FUNCTIONAL|NON_FUNCTIONAL|CONSTRAINT)$")
    priority: str = Field(..., pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")

class RequirementCreate(RequirementBase):
    source: str = Field("HUMAN_CREATED", pattern="^(AI_GENERATED|HUMAN_CREATED|AI_REFINED|HUMAN_REFINED)$")
    status: str = Field("DRAFT", pattern="^(DRAFT|IN_REVIEW|APPROVED|REJECTED)$")
    confidence: Optional[float] = None

class RequirementUpdate(BaseModel):
    title: Optional[str] = Field(None, max_length=255)
    description: Optional[str] = Field(None, max_length=2000)
    requirement_type: Optional[str] = Field(None, pattern="^(FUNCTIONAL|NON_FUNCTIONAL|CONSTRAINT)$")
    priority: Optional[str] = Field(None, pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")
    status: Optional[str] = Field(None, pattern="^(DRAFT|IN_REVIEW|APPROVED|REJECTED)$")
    confidence: Optional[float] = None

class RequirementResponse(RequirementBase):
    id: uuid.UUID
    project_id: uuid.UUID
    source: str
    status: str
    confidence: Optional[float] = None
    created_by: Optional[uuid.UUID] = None
    approved_by: Optional[uuid.UUID] = None
    approved_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# =====================================================================
# 4. Project Actor Schemas
# =====================================================================

class ProjectActorBase(BaseModel):
    name: str = Field(..., max_length=255)
    description: str = Field(..., max_length=1000)
    actor_type: str = Field(..., pattern="^(HUMAN|ORGANIZATION|SYSTEM|EXTERNAL_SERVICE)$")

class ProjectActorCreate(ProjectActorBase):
    source: str = Field("AI_GENERATED", pattern="^(AI_GENERATED|HUMAN_CREATED|AI_REFINED|HUMAN_REFINED)$")

class ProjectActorResponse(ProjectActorBase):
    id: uuid.UUID
    project_id: uuid.UUID
    source: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

# =====================================================================
# 5. Use Case Schemas
# =====================================================================

class UseCaseBase(BaseModel):
    use_case_code: str = Field(..., max_length=50)
    title: str = Field(..., max_length=255)
    description: str = Field(..., max_length=1000)
    priority: str = Field(..., pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")

class UseCaseCreate(UseCaseBase):
    actor_id: Optional[uuid.UUID] = None
    source: str = Field("AI_GENERATED", pattern="^(AI_GENERATED|HUMAN_CREATED|AI_REFINED|HUMAN_REFINED)$")
    related_requirement_ids: List[uuid.UUID] = []

class UseCaseResponse(UseCaseBase):
    id: uuid.UUID
    project_id: uuid.UUID
    actor_id: Optional[uuid.UUID] = None
    source: str
    created_at: datetime
    updated_at: datetime
    requirements: List[RequirementResponse] = []

    model_config = ConfigDict(from_attributes=True)

# =====================================================================
# 6. Requirement Generation / Analysis Request Schemas
# =====================================================================

class RequirementAnalysisRequest(BaseModel):
    description: str = Field(..., min_length=10, max_length=5000, description="The user prompt detailing specific requirement context")

class RequirementAnalysisResult(BaseModel):
    actors: List[Dict[str, Any]]
    functional_requirements: List[Dict[str, Any]]
    non_functional_requirements: List[Dict[str, Any]]
    constraints: List[Dict[str, Any]]
    use_cases: List[Dict[str, Any]]
    user_stories: List[Dict[str, Any]]
    assumptions: List[str]
    ambiguities: List[str]
    risks: List[str]

class RequirementGenerationResponse(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    agent_type: str
    agent_version: str
    prompt_version: str
    model_provider: str
    model_name: str
    status: str
    latency_ms: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    input_payload: Dict[str, Any]
    output_payload: Optional[Dict[str, Any]] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    created_by: Optional[uuid.UUID] = None
    created_at: datetime
    completed_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)

class RequirementAnalysisResponse(BaseModel):
    generation_id: uuid.UUID
    status: str
    agent_type: str
    agent_version: str
    prompt_version: str
    model_provider: str
    model_name: str
    latency_ms: Optional[int] = None
    analysis: RequirementAnalysisResult
    reconciliation_summary: Optional[Dict[str, Any]] = None
