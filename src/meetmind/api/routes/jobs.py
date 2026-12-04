"""Job status HTTP routes."""

from uuid import UUID

from fastapi import APIRouter, Depends

from meetmind.api.deps import SessionDependency, require_authenticated_account
from meetmind.api.schemas.jobs import JobResponse
from meetmind.services.jobs import get_job

router = APIRouter(prefix="/v1", dependencies=[Depends(require_authenticated_account)])


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job_route(job_id: UUID, session: SessionDependency) -> JobResponse:
    """Return the current state of a tracked job."""

    return JobResponse.model_validate(get_job(session, job_id), from_attributes=True)
