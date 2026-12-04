"""Service health endpoint."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from meetmind import __version__
from meetmind.api.deps import get_app_settings
from meetmind.config import Settings

router = APIRouter()


class HealthResponse(BaseModel):
    """Health response contract."""

    status: str
    version: str


@router.get("/healthz", response_model=HealthResponse)
def health(settings: Annotated[Settings, Depends(get_app_settings)]) -> HealthResponse:
    """Return service liveness and version."""

    return HealthResponse(status="ok", version=settings.app_version or __version__)
