"""Owner-scoped participant management for a meeting.

Rules (Gate B of the stabilization plan; see docs/engineering/participant-management.md):

* Every operation authorizes the meeting owner first, then only ever touches
  participants of that one meeting. A participant ID from another meeting or
  another owner is indistinguishable from a missing one.
* Nothing is merged, linked or confirmed by name similarity. Merge and removal
  are explicit owner actions; removal that would clear task assignments needs
  an explicit acknowledgement.
* An email is only what the owner typed. Changing it withdraws confirmation.
* Edits are guarded by the participant's ``version`` so a stale editor cannot
  silently overwrite a newer change. AI processing and retries never write to
  this table, so they cannot undo a manual correction.
* ``meetings.participants`` mirrors the current display names for older readers.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.participant_repository import ParticipantRepository
from app.services.meeting_service import MeetingService
from shared.database.models.meeting import Meeting
from shared.database.models.meeting_participant import MeetingParticipant
from shared.exceptions.common import ConflictError, NotFoundError
from shared.exceptions.common import ValidationError as AppValidationError
from shared.schemas.participant import (
    ParticipantCreate,
    ParticipantImpact,
    ParticipantList,
    ParticipantMerge,
    ParticipantMergeResult,
    ParticipantPublic,
    ParticipantRemoval,
    ParticipantUpdate,
)
from shared.utils.participants import (
    MAX_PARTICIPANTS_PER_MEETING,
    name_key,
)

STALE_MESSAGE = "This participant was changed elsewhere. Reload and try again."
DUPLICATE_NAME_MESSAGE = (
    "Another participant in this meeting already has this name. "
    "Use a distinguishing name, or merge the two entries."
)
DUPLICATE_EMAIL_MESSAGE = (
    "Another participant in this meeting already uses this email address."
)
MAX_ALIASES = 20


def to_public(participant: MeetingParticipant) -> ParticipantPublic:
    return ParticipantPublic(
        id=str(participant.id),
        meeting_id=str(participant.meeting_id),
        display_name=participant.display_name,
        original_name=participant.original_name,
        email=participant.email,
        source=participant.source,
        identity_state="confirmed" if participant.confirmed_at else "unconfirmed",
        confirmed_at=participant.confirmed_at,
        name_corrected_at=participant.name_corrected_at,
        aliases=[str(alias) for alias in (participant.aliases or [])],
        version=participant.version,
        created_at=participant.created_at,
        updated_at=participant.updated_at,
    )


class ParticipantService:
    def __init__(
        self,
        session: AsyncSession,
        repository: ParticipantRepository,
        meeting_service: MeetingService,
    ) -> None:
        self._session = session
        self._repository = repository
        self._meeting_service = meeting_service

    # ---- reads -----------------------------------------------------------
    async def list_participants(
        self, meeting_id: str, user_id: UUID
    ) -> ParticipantList:
        meeting = await self._meeting_service.require_owned_meeting(meeting_id, user_id)
        rows = await self._repository.list_for_meeting(meeting.id)
        return ParticipantList(items=[to_public(row) for row in rows])

    async def impact(
        self, meeting_id: str, participant_id: str, user_id: UUID
    ) -> ParticipantImpact:
        meeting = await self._meeting_service.require_owned_meeting(meeting_id, user_id)
        participant = await self._require_participant(meeting.id, participant_id)
        return ParticipantImpact(
            participant_id=str(participant.id),
            assigned_tasks=await self._repository.count_assigned_tasks(
                meeting.id, participant.id
            ),
        )

    # ---- writes ----------------------------------------------------------
    async def add_participant(
        self, meeting_id: str, payload: ParticipantCreate, user_id: UUID
    ) -> ParticipantPublic:
        meeting = await self._lock_owned_meeting(meeting_id, user_id)
        existing = await self._repository.list_for_meeting(meeting.id)
        if len(existing) >= MAX_PARTICIPANTS_PER_MEETING:
            raise AppValidationError(
                f"A meeting can list at most {MAX_PARTICIPANTS_PER_MEETING} participants."
            )
        await self._require_unique(meeting.id, payload.display_name, payload.email)
        now = datetime.now(timezone.utc)
        participant = MeetingParticipant(
            meeting_id=meeting.id,
            display_name=payload.display_name,
            original_name=payload.display_name,
            email=payload.email,
            source="owner_added",
            confirmed_at=now if payload.confirmed else None,
            aliases=[],
            version=1,
        )
        await self._insert(participant)
        await self._sync_mirror(meeting)
        await self._session.commit()
        await self._session.refresh(participant)
        return to_public(participant)

    async def update_participant(
        self,
        meeting_id: str,
        participant_id: str,
        payload: ParticipantUpdate,
        user_id: UUID,
    ) -> ParticipantPublic:
        meeting = await self._lock_owned_meeting(meeting_id, user_id)
        participant = await self._require_participant(meeting.id, participant_id)
        if participant.version != payload.expected_version:
            raise ConflictError(STALE_MESSAGE)
        fields = payload.model_fields_set - {"expected_version"}
        if not fields:
            raise AppValidationError("Nothing to change.")

        now = datetime.now(timezone.utc)
        changed = False
        email_changed = False
        if "display_name" in fields:
            if payload.display_name is None:
                raise AppValidationError("Participant name is required.")
            if payload.display_name != participant.display_name:
                await self._require_unique(
                    meeting.id, payload.display_name, None, exclude_id=participant.id
                )
                participant.display_name = payload.display_name
                participant.name_corrected_at = now
                changed = True
        if "email" in fields and payload.email != participant.email:
            if payload.email is not None:
                await self._require_unique(
                    meeting.id, None, payload.email, exclude_id=participant.id
                )
            participant.email = payload.email
            email_changed = changed = True
        if email_changed and participant.confirmed_at is not None:
            # A different address is a different identity claim: never carry
            # the old confirmation over to it silently.
            participant.confirmed_at = None
        if payload.confirmed is True and participant.confirmed_at is None:
            participant.confirmed_at = now
            changed = True
        elif payload.confirmed is False and participant.confirmed_at is not None:
            participant.confirmed_at = None
            changed = True
        elif "confirmed" in fields and payload.confirmed is None:
            raise AppValidationError("confirmed must be true or false.")
        if not changed:
            return to_public(participant)

        participant.version += 1
        await self._flush()
        await self._sync_mirror(meeting)
        await self._session.commit()
        await self._session.refresh(participant)
        return to_public(participant)

    async def remove_participant(
        self,
        meeting_id: str,
        participant_id: str,
        user_id: UUID,
        *,
        confirm_unassign: bool,
        expected_version: int,
    ) -> ParticipantRemoval:
        meeting = await self._lock_owned_meeting(meeting_id, user_id)
        participant = await self._require_participant(meeting.id, participant_id)
        if participant.version != expected_version:
            # The owner confirmed removing the participant as they looked when the dialog opened.
            raise ConflictError(STALE_MESSAGE)
        assigned = await self._repository.count_assigned_tasks(meeting.id, participant.id)
        if assigned and not confirm_unassign:
            raise ConflictError(
                f"This participant is assigned to {assigned} task(s). "
                "Confirm to unassign them, then remove."
            )
        unassigned = (
            await self._repository.reassign_tasks(meeting.id, participant.id, None)
            if assigned
            else 0
        )
        removed_id = str(participant.id)
        await self._repository.delete(participant)
        await self._sync_mirror(meeting)
        await self._session.commit()
        return ParticipantRemoval(
            removed_participant_id=removed_id, unassigned_tasks=unassigned
        )

    async def merge_participants(
        self,
        meeting_id: str,
        participant_id: str,
        payload: ParticipantMerge,
        user_id: UUID,
    ) -> ParticipantMergeResult:
        meeting = await self._lock_owned_meeting(meeting_id, user_id)
        source = await self._require_participant(meeting.id, participant_id)
        target = await self._require_participant(meeting.id, payload.into_participant_id)
        if source.id == target.id:
            raise AppValidationError("Choose a different participant to merge into.")
        if (
            source.version != payload.expected_version
            or target.version != payload.target_expected_version
        ):
            raise ConflictError(STALE_MESSAGE)
        if source.email and target.email and source.email != target.email:
            raise ConflictError(
                "Both participants have different email addresses. "
                "Clear one of them before merging."
            )

        moved = await self._repository.reassign_tasks(meeting.id, source.id, target.id)
        aliases = [str(alias) for alias in (target.aliases or [])]
        for name in [source.display_name, source.original_name, *(source.aliases or [])]:
            name = str(name)
            if name_key(name) != name_key(target.display_name) and not any(
                name_key(name) == name_key(existing) for existing in aliases
            ):
                aliases.append(name)
        target.aliases = aliases[:MAX_ALIASES]
        inherited_email = source.email if not target.email else None
        source_id = str(source.id)
        # Delete first: the address is unique per meeting and the source still holds it.
        await self._repository.delete(source)
        if inherited_email:
            target.email = inherited_email
            # The address came from a different entry: it needs fresh confirmation.
            target.confirmed_at = None
        target.version += 1
        await self._flush()
        await self._sync_mirror(meeting)
        await self._session.commit()
        await self._session.refresh(target)
        return ParticipantMergeResult(
            participant=to_public(target),
            merged_participant_id=source_id,
            reassigned_tasks=moved,
        )

    # ---- helpers ---------------------------------------------------------
    async def _lock_owned_meeting(self, meeting_id: str, user_id: UUID) -> Meeting:
        """Authorize, then serialize concurrent edits of this meeting's participants."""
        # Authorize first without a lock, so a non-owner can never hold the owner's lock.
        await self._meeting_service.require_owned_meeting(meeting_id, user_id)
        return await self._meeting_service.require_owned_meeting(
            meeting_id, user_id, for_update=True
        )

    async def _require_participant(
        self, meeting_uuid: UUID, participant_id: str
    ) -> MeetingParticipant:
        try:
            identifier = UUID(participant_id)
        except (TypeError, ValueError):
            raise NotFoundError("Participant not found.") from None
        participant = await self._repository.get(meeting_uuid, identifier)
        if participant is None:
            raise NotFoundError("Participant not found.")
        return participant

    async def _require_unique(
        self,
        meeting_uuid: UUID,
        name: str | None,
        email: str | None,
        *,
        exclude_id: UUID | None = None,
    ) -> None:
        if name is not None and await self._repository.find_by_name_key(
            meeting_uuid, name_key(name), exclude_id=exclude_id
        ):
            raise ConflictError(DUPLICATE_NAME_MESSAGE)
        if email is not None and await self._repository.find_by_email(
            meeting_uuid, email, exclude_id=exclude_id
        ):
            raise ConflictError(DUPLICATE_EMAIL_MESSAGE)

    async def _insert(self, participant: MeetingParticipant) -> None:
        try:
            await self._repository.add(participant)
        except IntegrityError as error:
            await self._session.rollback()
            raise ConflictError(self._duplicate_message(error)) from None

    async def _flush(self) -> None:
        try:
            await self._session.flush()
        except IntegrityError as error:
            # The pre-checks make this a lost race; never surface a raw DB error.
            await self._session.rollback()
            raise ConflictError(self._duplicate_message(error)) from None

    @staticmethod
    def _duplicate_message(error: IntegrityError) -> str:
        return DUPLICATE_EMAIL_MESSAGE if "meeting_email" in str(error.orig) else DUPLICATE_NAME_MESSAGE

    async def _sync_mirror(self, meeting: Meeting) -> None:
        rows = await self._repository.list_for_meeting(meeting.id)
        meeting.participants = [row.display_name for row in rows]
        await self._session.flush()


__all__ = ["ParticipantService", "to_public"]
