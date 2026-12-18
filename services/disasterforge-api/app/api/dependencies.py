import uuid
from typing import List
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.services.auth import decode_access_token
from app.repositories.user import user_repository
from app.repositories.organization import org_repository
from app.repositories.project import project_repository
from app.models.user import User
from app.models.organization import OrganizationMembership
from app.models.project import ProjectMembership
from app.services.application_generation_coordinator import (
    ApplicationGenerationCoordinator,
    application_generation_coordinator,
)

# Set up OAuth2 flow token URL
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")

async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db)
) -> User:
    """
    Decodes the JWT token to fetch the current authenticated user.
    Raises 401 Unauthorized if invalid or expired.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_access_token(token)
    if payload is None:
        raise credentials_exception

    user_id_str: str | None = payload.get("sub")
    if user_id_str is None:
        raise credentials_exception

    try:
        user_id = uuid.UUID(user_id_str)
    except ValueError:
        raise credentials_exception

    user = await user_repository.get_by_id(db, user_id)
    if user is None:
        raise credentials_exception

    return user


async def require_organization_member(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> OrganizationMembership:
    """
    Requires the user to be a member of the specified organization.
    Returns the OrganizationMembership record.
    """
    membership = await org_repository.get_member(db, organization_id, current_user.id)
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a member of this organization."
        )
    return membership


class RequireOrganizationRole:
    """
    FastAPI dependency factory enforcing organization-level roles (e.g. OWNER, ADMIN).
    """
    def __init__(self, allowed_roles: List[str]):
        self.allowed_roles = allowed_roles

    async def __call__(
        self,
        organization_id: uuid.UUID,
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(get_current_user)
    ) -> OrganizationMembership:
        membership = await org_repository.get_member(db, organization_id, current_user.id)
        if not membership or membership.role not in self.allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Requires one of these roles: {self.allowed_roles}"
            )
        return membership


async def require_project_member(
    project_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
) -> ProjectMembership:
    """
    Requires the user to be a member of the specified project.
    Returns the ProjectMembership record.
    """
    membership = await project_repository.get_member(db, project_id, current_user.id)
    if not membership:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not a member of this project."
        )
    return membership


class RequireProjectRole:
    """
    FastAPI dependency factory enforcing project-level roles (e.g. OWNER, MANAGER, DEVELOPER).
    """
    def __init__(self, allowed_roles: List[str]):
        self.allowed_roles = allowed_roles

    async def __call__(
        self,
        project_id: uuid.UUID,
        db: AsyncSession = Depends(get_db),
        current_user: User = Depends(get_current_user)
    ) -> ProjectMembership:
        membership = await project_repository.get_member(db, project_id, current_user.id)
        if not membership or membership.role not in self.allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Project requires one of these roles: {self.allowed_roles}"
            )
        return membership


def get_application_generation_coordinator() -> ApplicationGenerationCoordinator:
    """Dependency providing the application-generation coordinator singleton."""
    return application_generation_coordinator
