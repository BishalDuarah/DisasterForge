import uuid
from datetime import datetime
from typing import List, Optional, Any, Dict
from pydantic import BaseModel, Field, ConfigDict, field_validator


# =====================================================================
# 1. Generation Request Schema
# =====================================================================

class PlanGenerationRequest(BaseModel):
    """Request schema for initiating project-plan generation."""
    project_id: uuid.UUID
    user_request: str = Field(
        ...,
        min_length=1,
        max_length=2000,
        description="User planning request describing scope and focus",
    )

    @field_validator("user_request")
    @classmethod
    def validate_user_request(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("user_request must not be empty or whitespace-only")
        return v.strip()

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "project_id": "550e8400-e29b-41d4-a716-446655440000",
                    "user_request": "Focus on MVP scope for the flood management system.",
                }
            ]
        }
    )


# =====================================================================
# 2. Traceability Reference Schemas (concise, no full ORM objects)
# =====================================================================

class RequirementRef(BaseModel):
    """Lightweight requirement reference for traceability."""
    id: uuid.UUID
    requirement_code: str

    model_config = ConfigDict(from_attributes=True)


class ComponentRef(BaseModel):
    """Lightweight architecture component reference for traceability."""
    id: uuid.UUID
    component_code: str
    name: str

    model_config = ConfigDict(from_attributes=True)


class ApiRef(BaseModel):
    """Lightweight architecture API reference for traceability."""
    id: uuid.UUID
    api_code: str
    name: str

    model_config = ConfigDict(from_attributes=True)


class DataEntityRef(BaseModel):
    """Lightweight architecture data entity reference for traceability."""
    id: uuid.UUID
    entity_code: str
    name: str

    model_config = ConfigDict(from_attributes=True)


# =====================================================================
# 3. Plan Hierarchy Response Schemas
# =====================================================================

class TaskResponse(BaseModel):
    """Response schema for a project task."""
    id: uuid.UUID
    plan_id: uuid.UUID
    epic_id: Optional[uuid.UUID] = None
    parent_task_id: Optional[uuid.UUID] = None
    task_code: str
    title: str
    description: str
    task_type: str
    priority: str
    status: str
    estimated_effort: float
    effort_unit: str
    order_index: int
    source: str
    created_at: datetime
    updated_at: datetime
    requirements: List[RequirementRef] = []
    components: List[ComponentRef] = []
    apis: List[ApiRef] = []
    data_entities: List[DataEntityRef] = []

    model_config = ConfigDict(from_attributes=True)


class DependencyResponse(BaseModel):
    """Response schema for a task dependency."""
    id: uuid.UUID
    plan_id: uuid.UUID
    predecessor_task_id: uuid.UUID
    successor_task_id: uuid.UUID
    dependency_type: str
    description: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class EpicResponse(BaseModel):
    """Response schema for a project epic."""
    id: uuid.UUID
    plan_id: uuid.UUID
    milestone_id: Optional[uuid.UUID] = None
    epic_code: str
    name: str
    description: str
    priority: str
    order_index: int
    source: str
    created_at: datetime
    updated_at: datetime
    requirements: List[RequirementRef] = []
    tasks: List[TaskResponse] = []

    model_config = ConfigDict(from_attributes=True)


class MilestoneResponse(BaseModel):
    """Response schema for a project milestone."""
    id: uuid.UUID
    plan_id: uuid.UUID
    milestone_code: str
    name: str
    description: str
    order_index: int
    target_description: str
    source: str
    created_at: datetime
    updated_at: datetime
    requirements: List[RequirementRef] = []
    epics: List[EpicResponse] = []

    model_config = ConfigDict(from_attributes=True)


# =====================================================================
# 4. ProjectPlan Response Schemas
# =====================================================================

class ProjectPlanResponse(BaseModel):
    """Full response schema for a project plan."""
    id: uuid.UUID
    project_id: uuid.UUID
    version: int
    title: str
    description: str
    status: str
    source: str
    source_architecture_id: uuid.UUID
    source_architecture_version: int
    created_by: Optional[uuid.UUID] = None
    approved_by: Optional[uuid.UUID] = None
    approved_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    milestones: List[MilestoneResponse] = []
    dependencies: List[DependencyResponse] = []

    model_config = ConfigDict(from_attributes=True)


class ProjectPlanSummary(BaseModel):
    """Lightweight summary schema for plan listings."""
    id: uuid.UUID
    project_id: uuid.UUID
    version: int
    title: str
    status: str
    source: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# =====================================================================
# 5. Status Transition Response Schema
# =====================================================================

class PlanStatusTransitionResponse(BaseModel):
    """Response schema for plan status transition operations."""
    id: uuid.UUID
    project_id: uuid.UUID
    version: int
    title: str
    status: str
    approved_by: Optional[uuid.UUID] = None
    approved_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


# =====================================================================
# 6. Generation Response Schemas
# =====================================================================

class PlanGenerationResponse(BaseModel):
    """Response schema for project-plan generation audit information."""
    id: uuid.UUID
    project_id: uuid.UUID
    plan_id: Optional[uuid.UUID] = None
    source_architecture_id: uuid.UUID
    source_architecture_version: int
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
    created_by: Optional[uuid.UUID] = None
    created_at: datetime
    completed_at: Optional[datetime] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
