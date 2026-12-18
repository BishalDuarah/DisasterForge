from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from app.core.config import settings
from app.db.session import get_db

router = APIRouter()

@router.get("", status_code=status.HTTP_200_OK)
async def get_health():
    """
    Liveness probe. Checks if the API service is up and running.
    Does not verify external dependencies.
    """
    return {
        "status": "ok",
        "service": "disasterforge-api",
        "version": settings.APP_VERSION
    }

@router.get("/ready", status_code=status.HTTP_200_OK)
async def get_ready(db: AsyncSession = Depends(get_db)):
    """
    Readiness probe. Verifies that the API service can successfully
    communicate with PostgreSQL.
    """
    try:
        # Simple async ping query
        await db.execute(text("SELECT 1"))
        return {
            "status": "ready",
            "database": "connected",
            "service": "disasterforge-api",
            "version": settings.APP_VERSION
        }
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "status": "unready",
                "database": "disconnected",
                "error": str(e),
                "service": "disasterforge-api",
                "version": settings.APP_VERSION
            }
        )
