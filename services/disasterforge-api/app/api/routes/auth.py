from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi.security import OAuth2PasswordRequestForm
from app.db.session import get_db
from app.repositories.user import user_repository
from app.schemas.user import UserCreate, UserResponse, LoginRequest, TokenResponse
from app.services.security import hash_password, verify_password
from app.services.auth import create_access_token
from app.api.dependencies import get_current_user
from app.models.user import User

router = APIRouter()

@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(
    obj_in: UserCreate,
    db: AsyncSession = Depends(get_db)
):
    """
    Registers a new user. Performs validation checks (e.g. unique email normalization).
    """
    existing_user = await user_repository.get_by_email(db, obj_in.email)
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email address already exists."
        )

    # Hash the password and save
    pwd_hash = hash_password(obj_in.password)
    user = await user_repository.create(db, obj_in, pwd_hash)
    await db.commit()
    await db.refresh(user)
    return user


@router.post("/login", response_model=TokenResponse)
async def login(
    login_data: LoginRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    Authenticates a user and returns a JWT access token.
    Exposes safe generic error messages on failure.
    """
    user = await user_repository.get_by_email(db, login_data.email)
    if not user or not verify_password(login_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password."
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User account is deactivated."
        )

    access_token = create_access_token(data={"sub": str(user.id)})
    return {
        "access_token": access_token,
        "token_type": "bearer"
    }


@router.get("/me", response_model=UserResponse)
async def get_me(
    current_user: User = Depends(get_current_user)
):
    """
    Returns the currently authenticated user's details.
    Used by the client to restore session state.
    """
    return current_user
