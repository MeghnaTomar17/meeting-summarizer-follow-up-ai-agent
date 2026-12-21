"""Authenticated owner-scoped meeting participant APIs."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_authenticated_user_id
from app.repositories.participant_repository import ParticipantRepository
from app.routes.meetings import get_meeting_service
from app.services.meeting_service import MeetingService
from app.services.participant_service import ParticipantService
from shared.database.session import get_db_session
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

router = APIRouter(prefix="/meetings/{meeting_id}/participants", tags=["participants"])


async def get_participant_service(
    session: AsyncSession = Depends(get_db_session),
    meeting_service: MeetingService = Depends(get_meeting_service),
) -> ParticipantService:
    return ParticipantService(session, ParticipantRepository(session), meeting_service)


@router.get("", response_model=ParticipantList)
async def list_participants(
    meeting_id: str,
    user_id: UUID = Depends(get_authenticated_user_id),
    service: ParticipantService = Depends(get_participant_service),
) -> ParticipantList:
    return await service.list_participants(meeting_id, user_id)


@router.post("", response_model=ParticipantPublic, status_code=status.HTTP_201_CREATED)
async def add_participant(
    meeting_id: str,
    payload: ParticipantCreate,
    user_id: UUID = Depends(get_authenticated_user_id),
    service: ParticipantService = Depends(get_participant_service),
) -> ParticipantPublic:
    return await service.add_participant(meeting_id, payload, user_id)


@router.get("/{participant_id}/impact", response_model=ParticipantImpact)
async def participant_impact(
    meeting_id: str,
    participant_id: str,
    user_id: UUID = Depends(get_authenticated_user_id),
    service: ParticipantService = Depends(get_participant_service),
) -> ParticipantImpact:
    return await service.impact(meeting_id, participant_id, user_id)


@router.patch("/{participant_id}", response_model=ParticipantPublic)
async def update_participant(
    meeting_id: str,
    participant_id: str,
    payload: ParticipantUpdate,
    user_id: UUID = Depends(get_authenticated_user_id),
    service: ParticipantService = Depends(get_participant_service),
) -> ParticipantPublic:
    return await service.update_participant(meeting_id, participant_id, payload, user_id)


@router.post("/{participant_id}/merge", response_model=ParticipantMergeResult)
async def merge_participant(
    meeting_id: str,
    participant_id: str,
    payload: ParticipantMerge,
    user_id: UUID = Depends(get_authenticated_user_id),
    service: ParticipantService = Depends(get_participant_service),
) -> ParticipantMergeResult:
    return await service.merge_participants(meeting_id, participant_id, payload, user_id)


@router.delete("/{participant_id}", response_model=ParticipantRemoval)
async def remove_participant(
    meeting_id: str,
    participant_id: str,
    expected_version: int = Query(ge=1),
    confirm_unassign: bool = Query(default=False),
    user_id: UUID = Depends(get_authenticated_user_id),
    service: ParticipantService = Depends(get_participant_service),
) -> ParticipantRemoval:
    return await service.remove_participant(
        meeting_id, participant_id, user_id,
        confirm_unassign=confirm_unassign, expected_version=expected_version,
    )
