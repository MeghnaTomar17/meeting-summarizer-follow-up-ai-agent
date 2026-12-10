"""Participant identity policy for task assignees and follow-up recipients.

Approved rule (execution-plan Phase 3, roadmap Phase 7.3):

* Transcript speakers, meeting participants and AI output are unverified
  strings. Nothing resolves a name, an email local-part or a model-supplied ID
  into a user identity automatically.
* A task assignee is set only by the authenticated meeting owner, and only to
  a user who currently holds a membership (owner, admin or member) in the
  meeting's organization. Unknown users, non-members and users from another
  organization are rejected with the same generic error, so the API does not
  disclose which accounts exist.
* Follow-up recipients are confirmed only by the meeting owner. Model
  suggestions are stored separately and never become confirmed recipients.
  Drafts stay review-only: there is no sending, scheduling or "sent" state
  until a Gmail workflow with explicit owner confirmation exists (Phase 16).
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from shared.database.models.organization_membership import OrganizationRole
from shared.exceptions.common import ValidationError as AppValidationError

INELIGIBLE_ASSIGNEE_MESSAGE = "Assignee is not eligible for this meeting."
ELIGIBLE_ASSIGNEE_ROLES = frozenset(
    {OrganizationRole.OWNER, OrganizationRole.ADMIN, OrganizationRole.MEMBER}
)


class _MembershipLookup(Protocol):
    async def get_role(
        self, organization_id: UUID, user_id: UUID
    ) -> OrganizationRole | None: ...


class _MeetingIdentity(Protocol):
    organization_id: UUID


class AssigneeEligibility:
    """Check that an owner-chosen assignee belongs to the meeting's organization."""

    def __init__(self, membership_lookup: _MembershipLookup) -> None:
        self._membership_lookup = membership_lookup

    async def require_eligible(
        self, meeting: _MeetingIdentity, assignee_id: UUID
    ) -> None:
        role = await self._membership_lookup.get_role(
            meeting.organization_id, assignee_id
        )
        if role is None or OrganizationRole(role) not in ELIGIBLE_ASSIGNEE_ROLES:
            raise AppValidationError(INELIGIBLE_ASSIGNEE_MESSAGE)


__all__ = [
    "AssigneeEligibility",
    "ELIGIBLE_ASSIGNEE_ROLES",
    "INELIGIBLE_ASSIGNEE_MESSAGE",
]
