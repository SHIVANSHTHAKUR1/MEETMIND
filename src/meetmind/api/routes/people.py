"""Account-scoped people directory routes."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from meetmind.api.deps import SessionDependency, require_authenticated_account
from meetmind.api.schemas.people import (
    PeopleDirectoryResponse,
    PersonDirectoryItem,
)
from meetmind.services.people import list_account_people

router = APIRouter(prefix="/v1", dependencies=[Depends(require_authenticated_account)])


@router.get("/people", response_model=PeopleDirectoryResponse)
def list_people_route(
    session: SessionDependency,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    search: Annotated[str | None, Query(max_length=100)] = None,
) -> PeopleDirectoryResponse:
    """List people previously entered by the authenticated account."""

    rows, total = list_account_people(
        session,
        limit=limit,
        offset=offset,
        search=search,
    )
    return PeopleDirectoryResponse(
        items=[
            PersonDirectoryItem(
                id=person.id,
                name=person.name,
                email=person.email,
                meeting_count=meeting_count,
            )
            for person, meeting_count in rows
        ],
        total=total,
    )
