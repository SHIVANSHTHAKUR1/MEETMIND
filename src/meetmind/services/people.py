"""Account-scoped participant directory use cases."""

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from meetmind.db.models import MeetingParticipant, Person
from meetmind.services.ownership import account_id_for_session


def list_account_people(
    session: Session,
    *,
    limit: int,
    offset: int,
    search: str | None = None,
) -> tuple[list[tuple[Person, int]], int]:
    """Return the authenticated account's people and meeting counts."""

    filters = [Person.owner_id == account_id_for_session(session)]
    search_text = search.strip().lower() if search else ""
    if search_text:
        escaped = (
            search_text.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        pattern = f"%{escaped}%"
        filters.append(
            or_(
                Person.name.ilike(pattern, escape="\\"),
                Person.email.ilike(pattern, escape="\\"),
            )
        )

    query = (
        select(
            Person,
            func.count(func.distinct(MeetingParticipant.meeting_id)).label(
                "meeting_count"
            ),
        )
        .outerjoin(MeetingParticipant, MeetingParticipant.person_id == Person.id)
        .where(*filters)
        .group_by(Person.id, Person.name, Person.email)
        .order_by(func.lower(Person.name), Person.email)
    )
    rows = session.execute(query.limit(limit).offset(offset)).all()
    total = session.scalar(
        select(func.count()).select_from(Person).where(*filters)
    ) or 0
    return [(person, meeting_count) for person, meeting_count in rows], total
