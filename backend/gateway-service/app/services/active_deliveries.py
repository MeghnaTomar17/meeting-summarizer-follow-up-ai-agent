"""In-process guard metadata for delivery requests currently awaiting Gmail."""

from uuid import UUID

_active: set[tuple[UUID, UUID, UUID]] = set()


def start(owner_id: UUID, meeting_id: UUID, followup_id: UUID) -> None:
    _active.add((owner_id, meeting_id, followup_id))


def finish(owner_id: UUID, meeting_id: UUID, followup_id: UUID) -> None:
    _active.discard((owner_id, meeting_id, followup_id))


def for_owner(owner_id: UUID) -> set[tuple[UUID, UUID]]:
    return {(meeting_id, followup_id) for owner, meeting_id, followup_id in _active if owner == owner_id}
