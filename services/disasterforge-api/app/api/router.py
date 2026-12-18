from fastapi import APIRouter
from app.api.routes import health, auth, organizations, projects, requirements

api_router = APIRouter()

# Include Sprint 0 routes
api_router.include_router(health.router, prefix="/health", tags=["Health"])

# Include Sprint 1 routes
api_router.include_router(auth.router, prefix="/auth", tags=["Authentication"])
api_router.include_router(organizations.router, prefix="/organizations", tags=["Organizations"])
api_router.include_router(projects.router, prefix="/projects", tags=["Projects"])

# Include Sprint 2 routes
api_router.include_router(requirements.router, prefix="/projects", tags=["Requirements"])

# Include Sprint 3 routes
from app.api.routes import architecture
api_router.include_router(architecture.router, prefix="/projects", tags=["Architecture"])

# Include Sprint 4 routes
from app.api.routes import plan
api_router.include_router(plan.router, prefix="/projects", tags=["Plans"])

# Include Sprint 6 routes
from app.api.routes import applications
api_router.include_router(applications.router, prefix="/projects", tags=["Applications"])
