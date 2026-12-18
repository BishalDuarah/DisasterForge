import uuid
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.user import User
from app.schemas.user import UserCreate

class UserRepository:
    async def get_by_id(self, db: AsyncSession, user_id: uuid.UUID) -> User | None:
        """
        Retrieves a user by their UUID.
        """
        result = await db.execute(select(User).filter(User.id == user_id))
        return result.scalars().first()

    async def get_by_email(self, db: AsyncSession, email: str) -> User | None:
        """
        Retrieves a user by their email address.
        """
        # Normalize email for case-insensitive lookup
        normalized_email = email.lower().strip()
        result = await db.execute(select(User).filter(User.email == normalized_email))
        return result.scalars().first()

    async def create(self, db: AsyncSession, obj_in: UserCreate, password_hash: str) -> User:
        """
        Creates a new user record in the database.
        """
        db_obj = User(
            name=obj_in.name.strip(),
            email=obj_in.email.lower().strip(),
            password_hash=password_hash,
            is_active=True
        )
        db.add(db_obj)
        await db.flush() # flush to generate id and timestamps
        return db_obj

user_repository = UserRepository()
