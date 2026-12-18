import uuid
from datetime import datetime
from pydantic import BaseModel, Field

class ProjectBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="Name of the project")
    description: str | None = Field(None, max_length=1000, description="Description of the project")
    disaster_type: str = Field(..., min_length=1, max_length=100, description="Project disaster type metadata (e.g. flood, earthquake)")

class ProjectCreate(ProjectBase):
    organization_id: uuid.UUID

class ProjectUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = Field(None, max_length=1000)
    disaster_type: str | None = Field(None, min_length=1, max_length=100)
    status: str | None = Field(None, pattern="^(ACTIVE|ARCHIVED)$")

class ProjectResponse(ProjectBase):
    id: uuid.UUID
    organization_id: uuid.UUID
    status: str
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class ProjectMemberResponse(BaseModel):
    user_id: uuid.UUID
    project_id: uuid.UUID
    role: str
    name: str
    email: str
    created_at: datetime

    class Config:
        from_attributes = True

class ProjectMemberCreate(BaseModel):
    user_id: uuid.UUID
    role: str = Field("DEVELOPER", pattern="^(OWNER|MANAGER|DEVELOPER|RESEARCHER|REVIEWER)$")

class ProjectMemberUpdate(BaseModel):
    role: str = Field(..., pattern="^(OWNER|MANAGER|DEVELOPER|RESEARCHER|REVIEWER)$")
