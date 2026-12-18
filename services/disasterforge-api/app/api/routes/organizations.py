import uuid
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.session import get_db
from app.repositories.organization import org_repository
from app.repositories.user import user_repository
from app.services.organization import org_service
from app.schemas.organization import (
    OrganizationCreate,
    OrganizationUpdate,
    OrganizationResponse,
    OrganizationMemberResponse,
    OrganizationMemberCreate,
    OrganizationMemberUpdate
)
from app.api.dependencies import (
    get_current_user,
    require_organization_member,
    RequireOrganizationRole
)
from app.models.user import User
from app.models.organization import OrganizationMembership

router = APIRouter()

@router.post("", response_model=OrganizationResponse, status_code=status.HTTP_201_CREATED)
async def create_organization(
    org_in: OrganizationCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Creates a new organization. The creator automatically becomes the OWNER.
    """
    org = await org_service.create_organization(
        db,
        name=org_in.name,
        description=org_in.description,
        creator_id=current_user.id
    )
    return org


@router.get("", response_model=List[OrganizationResponse])
async def list_organizations(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Lists all organizations the current authenticated user belongs to.
    """
    orgs = await org_repository.list_for_user(db, current_user.id)
    return orgs


@router.get("/{organization_id}", response_model=OrganizationResponse)
async def get_organization(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_organization_member)
):
    """
    Gets details of a specific organization. Requires membership.
    """
    org = await org_repository.get_by_id(db, organization_id)
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found."
        )
    return org


@router.patch("/{organization_id}", response_model=OrganizationResponse)
async def update_organization(
    organization_id: uuid.UUID,
    org_in: OrganizationUpdate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(RequireOrganizationRole(["OWNER", "ADMIN"]))
):
    """
    Updates organization properties. Requires OWNER or ADMIN role.
    """
    org = await org_repository.get_by_id(db, organization_id)
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found."
        )
    updated_org = await org_repository.update(db, org, org_in)
    await db.commit()
    await db.refresh(updated_org)
    return updated_org


# --- Organization Membership Routes ---

@router.get("/{organization_id}/members", response_model=List[OrganizationMemberResponse])
async def list_organization_members(
    organization_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(require_organization_member)
):
    """
    Lists all members of the organization. Requires membership.
    """
    member_pairs = await org_repository.list_members(db, organization_id)

    # Flatten the SQLAlchemy (membership, user) tuple into the response schema
    response = []
    for m, u in member_pairs:
        response.append({
            "user_id": m.user_id,
            "organization_id": m.organization_id,
            "role": m.role,
            "name": u.name,
            "email": u.email,
            "created_at": m.created_at
        })
    return response


@router.post("/{organization_id}/members", response_model=OrganizationMemberResponse, status_code=status.HTTP_201_CREATED)
async def add_organization_member(
    organization_id: uuid.UUID,
    member_in: OrganizationMemberCreate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(RequireOrganizationRole(["OWNER", "ADMIN"]))
):
    """
    Adds a user to the organization. Requires OWNER or ADMIN role.
    """
    # Verify user exists
    target_user = await user_repository.get_by_id(db, member_in.user_id)
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found."
        )

    # Check if already a member
    existing_member = await org_repository.get_member(db, organization_id, member_in.user_id)
    if existing_member:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User is already a member of this organization."
        )

    # Prevent non-owners from adding owners
    if member_in.role == "OWNER" and membership.role != "OWNER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owners can add other owners."
        )

    m = await org_repository.add_member(db, organization_id, member_in.user_id, member_in.role)
    await db.commit()

    return {
        "user_id": m.user_id,
        "organization_id": m.organization_id,
        "role": m.role,
        "name": target_user.name,
        "email": target_user.email,
        "created_at": m.created_at
    }


@router.patch("/{organization_id}/members/{user_id}", response_model=OrganizationMemberResponse)
async def update_organization_member(
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    member_in: OrganizationMemberUpdate,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(RequireOrganizationRole(["OWNER", "ADMIN"]))
):
    """
    Updates the role of an organization member. Requires OWNER or ADMIN.
    """
    target_membership = await org_repository.get_member(db, organization_id, user_id)
    if not target_membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Membership record not found."
        )

    # Validate auth boundary
    if target_membership.role == "OWNER" and membership.role != "OWNER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owners can modify other owner roles."
        )
    if member_in.role == "OWNER" and membership.role != "OWNER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owners can promote members to OWNER."
        )

    # Check last owner guard
    if target_membership.role == "OWNER" and member_in.role != "OWNER":
        owner_count = await org_repository.get_owner_count(db, organization_id)
        if owner_count <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot demote the last OWNER of this organization."
            )

    updated_m = await org_repository.update_member_role(db, target_membership, member_in.role)
    await db.commit()

    target_user = await user_repository.get_by_id(db, user_id)
    return {
        "user_id": updated_m.user_id,
        "organization_id": updated_m.organization_id,
        "role": updated_m.role,
        "name": target_user.name,
        "email": target_user.email,
        "created_at": updated_m.created_at
    }


@router.delete("/{organization_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_organization_member(
    organization_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    membership: OrganizationMembership = Depends(RequireOrganizationRole(["OWNER", "ADMIN"]))
):
    """
    Removes a member from the organization. Requires OWNER or ADMIN.
    """
    target_membership = await org_repository.get_member(db, organization_id, user_id)
    if not target_membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Membership record not found."
        )

    # If deleting an OWNER, must be an OWNER
    if target_membership.role == "OWNER" and membership.role != "OWNER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only owners can remove other owners."
        )

    # Check last owner guard
    if target_membership.role == "OWNER":
        owner_count = await org_repository.get_owner_count(db, organization_id)
        if owner_count <= 1:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot remove the last OWNER of this organization."
            )

    await org_repository.remove_member(db, target_membership)
    await db.commit()
