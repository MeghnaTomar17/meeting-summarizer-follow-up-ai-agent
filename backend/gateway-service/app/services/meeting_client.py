"""Authenticated Gateway client for the Meeting Service internal API."""

from __future__ import annotations

from uuid import UUID

import httpx

from app.config.settings import GatewaySettings
from shared.exceptions.common import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ServiceUnavailableError,
    ValidationError,
)
from shared.schemas.meeting import (
    MeetingCollectionItem,
    MeetingCreateRequest,
    MeetingPublic,
    MeetingStatus,
    MeetingUpdate,
)
from shared.schemas.meeting_submission import MeetingSubmissionReceipt, MeetingSubmissionRequest
from shared.schemas.transcript import TranscriptInDB, TranscriptWrite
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
from shared.schemas.transcript_indexing import (
    TranscriptIndexSource,
    TranscriptSourceReference,
    TranscriptSourceValidationRequest,
    TranscriptSourceValidationResponse,
)
from shared.schemas.summary import SummaryBase, SummaryInDB
from shared.schemas.task import TaskBase, TaskInDB, TaskUpdate
from shared.schemas.decision import DecisionBase, DecisionInDB
from shared.schemas.followup import FollowupBase, FollowupInDB, FollowupUpdate
from shared.schemas.pagination import PaginatedResponse
from shared.schemas.cross_meeting import CrossMeetingDataQuery, CrossMeetingStructuredData
from shared.schemas.meeting_insight import MeetingInsightInDB
from shared.schemas.organization import PersonalOrganizationResponse
from shared.schemas.processing_status import MeetingProcessingStatus
from shared.schemas.analytics import (
    AnalyticsOverviewResponse,
    AnalyticsTrendsResponse,
    RecurringBlockersResponse,
    SpeakerParticipationResponse,
    TaskCompletionTrendsResponse,
    UpcomingFollowupsResponse,
    OverviewRecordsResponse,
    AttentionFollowupsResponse,
)
from shared.security.internal_principal import create_internal_principal


class MeetingServiceClient:
    """Call Meeting Service with a short-lived Gateway-signed principal."""

    def __init__(self, settings: GatewaySettings) -> None:
        self._settings = settings
        self._base_url = settings.meeting_service_url

    async def create_meeting(
        self,
        payload: MeetingCreateRequest,
        *,
        user_id: UUID,
        request_id: str | None,
    ) -> MeetingPublic:
        response = await self._request(
            "POST", "/meetings", payload.model_dump(mode="json"), user_id, request_id
        )
        return MeetingPublic.model_validate(response)

    async def submit_meeting(
        self,
        payload: MeetingSubmissionRequest,
        *,
        idempotency_key: str,
        user_id: UUID,
        request_id: str | None,
    ) -> MeetingSubmissionReceipt:
        response = await self._request(
            "POST",
            "/meetings/submit",
            payload.model_dump(mode="json"),
            user_id,
            request_id,
            extra_headers={"Idempotency-Key": idempotency_key},
        )
        return MeetingSubmissionReceipt.model_validate(response)

    async def get_personal_organization(
        self, *, user_id: UUID, request_id: str | None
    ) -> PersonalOrganizationResponse:
        response = await self._request(
            "GET", "/organizations/personal", None, user_id, request_id
        )
        return PersonalOrganizationResponse.model_validate(response)

    async def list_owned_meetings(
        self,
        *,
        page: int,
        page_size: int,
        user_id: UUID,
        request_id: str | None,
    ) -> PaginatedResponse[MeetingCollectionItem]:
        response = await self._request(
            "GET",
            f"/meetings/owned?page={page}&page_size={page_size}",
            None,
            user_id,
            request_id,
        )
        return PaginatedResponse[MeetingCollectionItem].model_validate(response)

    async def get_meeting(
        self, meeting_id: str, *, user_id: UUID, request_id: str | None
    ) -> MeetingPublic:
        response = await self._request(
            "GET", f"/meetings/{meeting_id}", None, user_id, request_id
        )
        return MeetingPublic.model_validate(response)

    async def list_meeting_insights(self, meeting_id: str, *, page: int, page_size: int, user_id: UUID, request_id: str | None) -> PaginatedResponse[MeetingInsightInDB]:
        response = await self._request("GET", f"/meetings/{meeting_id}/insights?page={page}&page_size={page_size}", None, user_id, request_id)
        return PaginatedResponse[MeetingInsightInDB].model_validate(response)

    async def claim_delivery(self, meeting: UUID, draft: UUID, reviewed, *, user_id, request_id):
        result = await self._request("POST", f"/meetings/{meeting}/followups/{draft}/claim",
                                     reviewed.model_dump(mode="json"), user_id, request_id)
        return UUID(result["attempt"])

    async def confirm_delivery(self, meeting: UUID, draft: UUID, attempt: UUID, receipt, *, user_id, request_id):
        result = await self._request("POST", f"/meetings/{meeting}/followups/{draft}/confirm/{attempt}",
                                     receipt.model_dump(), user_id, request_id)
        return FollowupInDB.model_validate(result)

    async def recover_processing(self, meeting_id: UUID, source_id: UUID, *, user_id: UUID, request_id: str | None):
        return MeetingProcessingStatus.model_validate(await self._request(
            "POST", f"/meetings/{meeting_id}/recover/{source_id}", None, user_id, request_id
        ))

    async def get_meeting_processing_status(self, meeting_id: str, *, user_id: UUID, request_id: str | None) -> MeetingProcessingStatus:
        response = await self._request("GET", f"/meetings/{meeting_id}/processing-status", None, user_id, request_id)
        return MeetingProcessingStatus.model_validate(response)

    async def update_meeting(
        self,
        meeting_id: str,
        payload: MeetingUpdate,
        *,
        user_id: UUID,
        request_id: str | None,
    ) -> MeetingPublic:
        response = await self._request(
            "PATCH",
            f"/meetings/{meeting_id}",
            payload.model_dump(exclude_unset=True, mode="json"),
            user_id,
            request_id,
        )
        return MeetingPublic.model_validate(response)

    async def update_meeting_status(
        self,
        meeting_id: str,
        status: MeetingStatus,
        *,
        user_id: UUID,
        request_id: str | None,
    ) -> MeetingPublic:
        response = await self._request(
            "PATCH",
            f"/meetings/{meeting_id}/status",
            {"status": status.value},
            user_id,
            request_id,
        )
        return MeetingPublic.model_validate(response)

    async def create_transcript(
        self,
        meeting_id: str,
        payload: TranscriptWrite,
        *,
        user_id: UUID,
        request_id: str | None,
    ) -> TranscriptInDB:
        response = await self._request(
            "POST",
            f"/meetings/{meeting_id}/transcript",
            payload.model_dump(mode="json"),
            user_id,
            request_id,
        )
        return TranscriptInDB.model_validate(response)

    async def get_transcript(
        self, meeting_id: str, *, user_id: UUID, request_id: str | None
    ) -> TranscriptInDB:
        response = await self._request(
            "GET", f"/meetings/{meeting_id}/transcript", None, user_id, request_id
        )
        return TranscriptInDB.model_validate(response)

    async def get_transcript_index_source(
        self, meeting_id: str, *, user_id: UUID, request_id: str | None
    ) -> TranscriptIndexSource:
        response = await self._request(
            "GET", f"/meetings/{meeting_id}/transcript/index-source", None,
            user_id, request_id,
        )
        return TranscriptIndexSource.model_validate(response)

    async def validate_current_transcript_sources(
        self,
        references: list[TranscriptSourceReference],
        *,
        user_id: UUID,
        request_id: str | None,
    ) -> TranscriptSourceValidationResponse:
        request = TranscriptSourceValidationRequest(references=references)
        response = await self._request(
            "POST",
            "/meetings/search-source-validation",
            request.model_dump(mode="json"),
            user_id,
            request_id,
        )
        return TranscriptSourceValidationResponse.model_validate(response)

    async def query_cross_meeting_data(
        self,
        query: CrossMeetingDataQuery,
        *,
        user_id: UUID,
        request_id: str | None,
    ) -> CrossMeetingStructuredData:
        response = await self._request(
            "POST", "/intelligence/structured-data",
            query.model_dump(mode="json"), user_id, request_id,
        )
        return CrossMeetingStructuredData.model_validate(response)

    async def get_analytics_overview(
        self,
        *,
        weeks: int,
        user_id: UUID,
        request_id: str | None,
    ) -> AnalyticsOverviewResponse:
        response = await self._request(
            "GET", f"/analytics/overview?weeks={weeks}", None, user_id, request_id
        )
        return AnalyticsOverviewResponse.model_validate(response)

    async def get_upcoming_followups(
        self,
        *,
        page: int,
        page_size: int,
        user_id: UUID,
        request_id: str | None,
    ) -> UpcomingFollowupsResponse:
        response = await self._request(
            "GET",
            f"/analytics/upcoming-followups?page={page}&page_size={page_size}",
            None,
            user_id,
            request_id,
        )
        return UpcomingFollowupsResponse.model_validate(response)

    async def get_overview_records(self, *, category: str, page: int, page_size: int, user_id: UUID, request_id: str | None) -> OverviewRecordsResponse:
        response = await self._request("GET", f"/analytics/overview-records/{category}?page={page}&page_size={page_size}", None, user_id, request_id)
        return OverviewRecordsResponse.model_validate(response)

    async def get_attention_followups(self, *, page: int, page_size: int, user_id: UUID, request_id: str | None, exclude_ids: list[UUID] | None = None) -> AttentionFollowupsResponse:
        suffix = "".join(f"&exclude_ids={item}" for item in (exclude_ids or []))
        response = await self._request("GET", f"/analytics/followups-requiring-attention?page={page}&page_size={page_size}{suffix}", None, user_id, request_id)
        return AttentionFollowupsResponse.model_validate(response)

    async def get_analytics_trends(
        self,
        *,
        weeks: int,
        topics_per_week: int,
        user_id: UUID,
        request_id: str | None,
    ) -> AnalyticsTrendsResponse:
        response = await self._request(
            "GET",
            f"/analytics/trends?weeks={weeks}&topics_per_week={topics_per_week}",
            None,
            user_id,
            request_id,
        )
        return AnalyticsTrendsResponse.model_validate(response)

    async def get_recurring_blockers(
        self,
        *,
        user_id: UUID,
        request_id: str | None,
    ) -> RecurringBlockersResponse:
        response = await self._request(
            "GET", "/analytics/recurring-blockers", None, user_id, request_id
        )
        return RecurringBlockersResponse.model_validate(response)

    async def get_task_completion_trends(
        self,
        *,
        user_id: UUID,
        request_id: str | None,
    ) -> TaskCompletionTrendsResponse:
        response = await self._request(
            "GET", "/analytics/task-completion-trends", None, user_id, request_id
        )
        return TaskCompletionTrendsResponse.model_validate(response)

    async def get_speaker_participation(
        self,
        *,
        meetings_limit: int,
        user_id: UUID,
        request_id: str | None,
    ) -> SpeakerParticipationResponse:
        response = await self._request(
            "GET",
            f"/analytics/speaker-participation?meetings_limit={meetings_limit}",
            None,
            user_id,
            request_id,
        )
        return SpeakerParticipationResponse.model_validate(response)

    async def replace_transcript(
        self,
        meeting_id: str,
        payload: TranscriptWrite,
        *,
        user_id: UUID,
        request_id: str | None,
    ) -> TranscriptInDB:
        response = await self._request(
            "PUT",
            f"/meetings/{meeting_id}/transcript",
            payload.model_dump(mode="json"),
            user_id,
            request_id,
        )
        return TranscriptInDB.model_validate(response)

    async def create_summary(self, meeting_id: str, payload: SummaryBase, *, user_id: UUID, request_id: str | None) -> SummaryInDB:
        return SummaryInDB.model_validate(await self._request("POST", f"/meetings/{meeting_id}/summaries", payload.model_dump(exclude={"meeting_id"}, mode="json"), user_id, request_id))

    async def list_summaries(self, meeting_id: str, *, page: int = 1, page_size: int = 20, user_id: UUID, request_id: str | None) -> PaginatedResponse[SummaryInDB]:
        result = await self._request("GET", f"/meetings/{meeting_id}/summaries?page={page}&page_size={page_size}", None, user_id, request_id)
        return PaginatedResponse[SummaryInDB].model_validate(result)

    async def get_summary(self, meeting_id: str, summary_id: str, *, latest: bool = False, user_id: UUID, request_id: str | None) -> SummaryInDB:
        path = f"/meetings/{meeting_id}/summaries/" + ("latest" if latest else summary_id)
        return SummaryInDB.model_validate(await self._request("GET", path, None, user_id, request_id))

    async def create_task(self, meeting_id: str, payload: TaskBase, *, user_id: UUID, request_id: str | None) -> TaskInDB:
        return TaskInDB.model_validate(await self._request("POST", f"/meetings/{meeting_id}/tasks", payload.model_dump(exclude={"meeting_id", "suggested_assignee_name"}, mode="json"), user_id, request_id))

    async def list_tasks(self, meeting_id: str, *, task_status: str | None = None, page: int = 1, page_size: int = 20, user_id: UUID, request_id: str | None) -> PaginatedResponse[TaskInDB]:
        path = f"/meetings/{meeting_id}/tasks?page={page}&page_size={page_size}" + (f"&status={task_status}" if task_status else "")
        return PaginatedResponse[TaskInDB].model_validate(await self._request("GET", path, None, user_id, request_id))

    async def get_task(self, meeting_id: str, task_id: str, *, user_id: UUID, request_id: str | None) -> TaskInDB:
        return TaskInDB.model_validate(await self._request("GET", f"/meetings/{meeting_id}/tasks/{task_id}", None, user_id, request_id))

    async def update_task(self, meeting_id: str, task_id: str, payload: TaskUpdate, *, user_id: UUID, request_id: str | None) -> TaskInDB:
        return TaskInDB.model_validate(await self._request("PATCH", f"/meetings/{meeting_id}/tasks/{task_id}", payload.model_dump(exclude_unset=True, mode="json"), user_id, request_id))

    async def list_participants(self, meeting_id: str, *, user_id: UUID, request_id: str | None) -> ParticipantList:
        return ParticipantList.model_validate(await self._request("GET", f"/meetings/{meeting_id}/participants", None, user_id, request_id))

    async def add_participant(self, meeting_id: str, payload: ParticipantCreate, *, user_id: UUID, request_id: str | None) -> ParticipantPublic:
        return ParticipantPublic.model_validate(await self._request("POST", f"/meetings/{meeting_id}/participants", payload.model_dump(mode="json"), user_id, request_id))

    async def update_participant(self, meeting_id: str, participant_id: str, payload: ParticipantUpdate, *, user_id: UUID, request_id: str | None) -> ParticipantPublic:
        return ParticipantPublic.model_validate(await self._request("PATCH", f"/meetings/{meeting_id}/participants/{participant_id}", payload.model_dump(exclude_unset=True, mode="json"), user_id, request_id))

    async def participant_impact(self, meeting_id: str, participant_id: str, *, user_id: UUID, request_id: str | None) -> ParticipantImpact:
        return ParticipantImpact.model_validate(await self._request("GET", f"/meetings/{meeting_id}/participants/{participant_id}/impact", None, user_id, request_id))

    async def merge_participant(self, meeting_id: str, participant_id: str, payload: ParticipantMerge, *, user_id: UUID, request_id: str | None) -> ParticipantMergeResult:
        return ParticipantMergeResult.model_validate(await self._request("POST", f"/meetings/{meeting_id}/participants/{participant_id}/merge", payload.model_dump(mode="json"), user_id, request_id))

    async def remove_participant(self, meeting_id: str, participant_id: str, *, confirm_unassign: bool, expected_version: int, user_id: UUID, request_id: str | None) -> ParticipantRemoval:
        suffix = f"?expected_version={int(expected_version)}" + ("&confirm_unassign=true" if confirm_unassign else "")
        return ParticipantRemoval.model_validate(await self._request("DELETE", f"/meetings/{meeting_id}/participants/{participant_id}{suffix}", None, user_id, request_id))

    async def create_decision(self, meeting_id: str, payload: DecisionBase, *, user_id: UUID, request_id: str | None) -> DecisionInDB:
        return DecisionInDB.model_validate(await self._request("POST", f"/meetings/{meeting_id}/decisions", payload.model_dump(exclude={"meeting_id"}, mode="json"), user_id, request_id))

    async def list_decisions(self, meeting_id: str, *, page: int = 1, page_size: int = 20, user_id: UUID, request_id: str | None) -> PaginatedResponse[DecisionInDB]:
        path = f"/meetings/{meeting_id}/decisions?page={page}&page_size={page_size}"
        return PaginatedResponse[DecisionInDB].model_validate(await self._request("GET", path, None, user_id, request_id))

    async def get_decision(self, meeting_id: str, decision_id: str, *, user_id: UUID, request_id: str | None) -> DecisionInDB:
        return DecisionInDB.model_validate(await self._request("GET", f"/meetings/{meeting_id}/decisions/{decision_id}", None, user_id, request_id))

    async def create_followup(self, meeting_id: str, payload: FollowupBase, *, user_id: UUID, request_id: str | None) -> FollowupInDB:
        return FollowupInDB.model_validate(await self._request("POST", f"/meetings/{meeting_id}/followups", payload.model_dump(exclude={"meeting_id", "suggested_recipients"}, mode="json"), user_id, request_id))

    async def list_followups(self, meeting_id: str, *, followup_status: str | None = None, page: int = 1, page_size: int = 20, user_id: UUID, request_id: str | None) -> PaginatedResponse[FollowupInDB]:
        path = f"/meetings/{meeting_id}/followups?page={page}&page_size={page_size}" + (f"&status={followup_status}" if followup_status else "")
        return PaginatedResponse[FollowupInDB].model_validate(await self._request("GET", path, None, user_id, request_id))

    async def get_followup(self, meeting_id: str, followup_id: str, *, user_id: UUID, request_id: str | None) -> FollowupInDB:
        return FollowupInDB.model_validate(await self._request("GET", f"/meetings/{meeting_id}/followups/{followup_id}", None, user_id, request_id))

    async def update_followup(self, meeting_id: str, followup_id: str, payload: FollowupUpdate, *, user_id: UUID, request_id: str | None) -> FollowupInDB:
        return FollowupInDB.model_validate(await self._request("PATCH", f"/meetings/{meeting_id}/followups/{followup_id}", payload.model_dump(exclude_unset=True, mode="json"), user_id, request_id))

    async def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, object] | None,
        user_id: UUID,
        request_id: str | None,
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> object:
        principal = create_internal_principal(
            user_id,
            private_key=self._settings.internal_principal_private_key.get_secret_value(),
            algorithm=self._settings.internal_principal_algorithm,
            issuer=self._settings.internal_principal_issuer,
            audience="meeting-service",
            expires_seconds=self._settings.internal_principal_expire_seconds,
        )
        headers = {"Authorization": f"Bearer {principal}"}
        if request_id:
            headers["X-Request-ID"] = request_id
        if extra_headers:
            headers.update(extra_headers)
        try:
            async with httpx.AsyncClient(base_url=self._base_url, timeout=10.0) as client:
                response = await client.request(method, path, json=payload, headers=headers)
        except httpx.HTTPError as error:
            raise ServiceUnavailableError("Meeting service is unavailable.") from error
        self._raise_for_error(response)
        body = response.json()
        if not isinstance(body, (dict, list)):
            raise ServiceUnavailableError("Meeting service returned an invalid response.")
        return body

    @staticmethod
    def _raise_for_error(response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        message = "Request failed."
        try:
            error = response.json().get("error", {})
            if isinstance(error, dict) and isinstance(error.get("message"), str):
                message = error["message"]
        except (ValueError, AttributeError):
            pass
        error_types = {
            403: ForbiddenError,
            404: NotFoundError,
            409: ConflictError,
            422: ValidationError,
        }
        error_type = error_types.get(response.status_code)
        if error_type is not None:
            raise error_type(message)
        raise ServiceUnavailableError("Meeting service is unavailable.")
