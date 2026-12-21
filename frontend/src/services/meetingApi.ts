import { apiClient } from "../utils/apiClient";

export type MeetingStatus = "pending" | "processing" | "ready" | "failed";
export type ProcessingStatus = "queued" | "running" | "completed" | "partial" | "failed";

export interface MeetingListItem {
  id: string;
  title: string;
  scheduled_at: string | null;
  status: MeetingStatus;
  processing_status: ProcessingStatus | null;
  created_at: string;
  updated_at: string;
}

export interface MeetingListResponse {
  items: MeetingListItem[];
  pagination: { page: number; page_size: number; total: number; total_pages: number };
}

export interface MeetingDetails extends Omit<MeetingListItem, "processing_status"> {
  description: string | null;
  participants: string[];
  timezone_name?: string | null;
}
export interface TranscriptSegment { index: number; speaker: string | null; text: string; start_ms: number | null; end_ms: number | null }
export interface TranscriptRecord { id: string; meeting_id: string; segments: TranscriptSegment[]; language: string; created_at: string; updated_at: string }
export interface SummaryRecord { id: string; meeting_id: string; content: string; key_topics: string[]; model_provider: string | null; model_name: string | null; version: number; created_at: string }
export interface TaskRecord { id: string; meeting_id: string; title: string; description: string | null; assignee_id: string | null; suggested_assignee_name?: string | null; assignee_participant_id?: string | null; assignee_participant_name?: string | null; version?: number; owner_edited_fields?: string[]; due_at: string | null; status: "open" | "in_progress" | "done" | "cancelled"; created_at: string; updated_at: string }
export interface DecisionRecord { id: string; meeting_id: string; statement: string; context: string | null; participants: string[]; created_at: string }
export interface InsightRecord { id: string; meeting_id: string; category: string; title: string; description: string; created_at: string }
export interface SuggestedRecipient { name: string | null; email: string | null }
export interface FollowupRecord { delivery_uncertain?: boolean; id: string; meeting_id: string; subject: string; body_html: string; recipients: string[]; suggested_recipients?: SuggestedRecipient[]; recipients_confirmed_at?: string | null; status: "draft" | "scheduled" | "sent" | "failed"; scheduled_at: string | null; sent_at: string | null; created_at: string }
export interface Page<T> { items: T[]; pagination: { page: number; page_size: number; total: number; total_pages: number } }
type JobStatus = "queued" | "running" | "completed" | "partial" | "failed";
export type TranscriptIndexingStatus = "pending" | "running" | "completed" | "failed" | "superseded";
export interface MeetingProcessingStatus {
  recovery_job_id?: string | null;
  operation_statuses?: Record<string, string>;
  failed_operations?: string[] | null;
  meeting_id: string;
  status: JobStatus | null;
  updated_at: string | null;
  completed_at: string | null;
  indexing_status: TranscriptIndexingStatus | null;
  indexing_updated_at: string | null;
  indexing_completed_at: string | null;
}

export interface MeetingCreateInput { organization_id: string; title: string; description?: string; scheduled_at?: string; timezone_name?: string; participants: string[] }
export interface TranscriptInput { language: string; segments: TranscriptSegment[] }
export type QueueOperation = "summary" | "tasks" | "decisions" | "follow_ups" | "insights";
export interface MeetingSubmissionInput {
  meeting: MeetingCreateInput;
  transcript: TranscriptInput;
  requested_operations: QueueOperation[];
}
export interface MeetingSubmissionReceipt {
  meeting_id: string;
  transcript_id: string;
  processing_status: "queued" | "running" | "completed" | "partial" | "failed";
}
export interface PersonalOrganization {
  id: string;
  name: string;
  role: "owner";
  created_at: string;
}

export interface TaskEditInput {
  expected_version: number; title?: string; description?: string | null;
  assignee_participant_id?: string | null; due?: { day: string; at?: string | null } | null;
}
export interface ParticipantRecord {
  id: string; meeting_id: string; display_name: string; original_name: string; email: string | null;
  source: "meeting_form" | "owner_added"; identity_state: "unconfirmed" | "confirmed";
  confirmed_at: string | null; name_corrected_at: string | null; aliases: string[]; version: number;
  created_at: string; updated_at: string;
}
export interface ParticipantUpdateInput { expected_version: number; display_name?: string; email?: string | null; confirmed?: boolean }

export const meetingApi = {
  getPersonalOrganization: () => apiClient.get<PersonalOrganization>("organizations/personal"),
  list: (page = 1, pageSize = 20) =>
    apiClient.get<MeetingListResponse>(`meetings?page=${page}&page_size=${pageSize}`),
  send: (meeting: string, draft: string, payload: {recipients: string[]; subject: string; body: string; confirmed: boolean}) =>
    apiClient.post<FollowupRecord>("integrations/gmail/" + encodeURIComponent(meeting) + "/" + encodeURIComponent(draft) + "/send",
      payload, {retryOnUnauthorized: false}),
  recover: (id: string, source: string) => apiClient.post<MeetingProcessingStatus>("meetings/" + encodeURIComponent(id) + "/recover/" + encodeURIComponent(source)),
  getById: (id: string) => apiClient.get<MeetingDetails>(`meetings/${encodeURIComponent(id)}`),
  getTranscript: (id: string) => apiClient.get<TranscriptRecord>(`meetings/${encodeURIComponent(id)}/transcript`),
  getSummary: (id: string) => apiClient.get<SummaryRecord>(`meetings/${encodeURIComponent(id)}/summaries/latest`),
  setTaskStatus: (meeting: string, task: string, status: "open" | "done") =>
    apiClient.patch<TaskRecord>(`meetings/${encodeURIComponent(meeting)}/tasks/${encodeURIComponent(task)}`, { status }),
  updateTask: (meeting: string, task: string, input: TaskEditInput) =>
    apiClient.patch<TaskRecord>(`meetings/${encodeURIComponent(meeting)}/tasks/${encodeURIComponent(task)}`, input),
  listTasks: (id: string) => apiClient.get<Page<TaskRecord>>(`meetings/${encodeURIComponent(id)}/tasks`),
  listDecisions: (id: string) => apiClient.get<Page<DecisionRecord>>(`meetings/${encodeURIComponent(id)}/decisions`),
  listInsights: (id: string) => apiClient.get<Page<InsightRecord>>(`meetings/${encodeURIComponent(id)}/insights`),
  listFollowups: (id: string) => apiClient.get<Page<FollowupRecord>>(`meetings/${encodeURIComponent(id)}/followups`),
  listParticipants: (id: string) => apiClient.get<{ items: ParticipantRecord[] }>(`meetings/${encodeURIComponent(id)}/participants`),
  addParticipant: (id: string, input: { display_name: string; email?: string; confirmed?: boolean }) =>
    apiClient.post<ParticipantRecord>(`meetings/${encodeURIComponent(id)}/participants`, input),
  updateParticipant: (id: string, participant: string, input: ParticipantUpdateInput) =>
    apiClient.patch<ParticipantRecord>(`meetings/${encodeURIComponent(id)}/participants/${encodeURIComponent(participant)}`, input),
  participantImpact: (id: string, participant: string) =>
    apiClient.get<{ participant_id: string; assigned_tasks: number }>(`meetings/${encodeURIComponent(id)}/participants/${encodeURIComponent(participant)}/impact`),
  mergeParticipant: (id: string, participant: string, input: { into_participant_id: string; expected_version: number; target_expected_version: number }) =>
    apiClient.post<{ participant: ParticipantRecord; merged_participant_id: string; reassigned_tasks: number }>(`meetings/${encodeURIComponent(id)}/participants/${encodeURIComponent(participant)}/merge`, input),
  removeParticipant: (id: string, participant: string, confirmUnassign: boolean, expectedVersion: number) =>
    apiClient.delete<{ removed_participant_id: string; unassigned_tasks: number }>(`meetings/${encodeURIComponent(id)}/participants/${encodeURIComponent(participant)}?expected_version=${expectedVersion}${confirmUnassign ? "&confirm_unassign=true" : ""}`),
  getProcessingStatus: (id: string) => apiClient.get<MeetingProcessingStatus>(`meetings/${encodeURIComponent(id)}/processing-status`),
  create: (input: MeetingCreateInput) => apiClient.post<MeetingDetails>("meetings", input),
  createTranscript: (id: string, input: TranscriptInput) => apiClient.post<TranscriptRecord>(`meetings/${encodeURIComponent(id)}/transcript`, input),
  submit: (input: MeetingSubmissionInput, idempotencyKey: string) =>
    apiClient.post<MeetingSubmissionReceipt>("meetings/submit", input, {
      headers: { "Idempotency-Key": idempotencyKey },
    }),
};
