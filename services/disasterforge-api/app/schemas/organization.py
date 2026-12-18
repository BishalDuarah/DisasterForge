import uuid
from datetime import datetime
from pydantic import BaseModel, Field

class OrganizationBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="Name of the organization")
    description: str | None = Field(None, max_length=1000, description="Description of the organization")

class OrganizationCreate(OrganizationBase):
    pass

class OrganizationUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = Field(None, max_length=1000)

class OrganizationResponse(OrganizationBase):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

class OrganizationMemberResponse(BaseModel):
    user_id: uuid.UUID
    organization_id: uuid.UUID
    role: str
    name: str
    email: str
    created_at: datetime

    class Config:
        from_attributes = True

class OrganizationMemberCreate(BaseModel):
    user_id: uuid.UUID
    role: str = Field("MEMBER", pattern="^(OWNER|ADMIN|MEMBER)$")

class OrganizationMemberUpdate(BaseModel):
    role: str = Field(..., pattern="^(OWNER|ADMIN|MEMBER)$")
