import sys
from pathlib import Path

# Add ai-engine path to python sys.path before app imports
ai_engine_path = Path(__file__).resolve().parent.parent.parent.parent / "services" / "ai-engine"
if ai_engine_path.exists() and str(ai_engine_path) not in sys.path:
    sys.path.append(str(ai_engine_path))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.api.router import api_router

# Initialize the FastAPI app
app = FastAPI(
    title="DisasterForge API",
    description="Backend API platform for AI-Assisted Disaster Response Application Development",
    version=settings.APP_VERSION,
    openapi_url="/api/v1/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc"
)

# Set up CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include versioned API router
app.include_router(api_router, prefix="/api/v1")

@app.get("/", tags=["Root"])
async def root():
    """
    Root endpoint for identifying the service.
    """
    return {
        "service": "disasterforge-api",
        "version": settings.APP_VERSION
    }
