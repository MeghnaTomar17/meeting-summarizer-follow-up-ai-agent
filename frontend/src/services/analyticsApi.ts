import { apiClient } from "../utils/apiClient";

export interface AnalyticsOverview {
  total_meetings: number;
  meetings_per_week: WeeklyMeetingCount[];
  open_tasks: number;
  completed_tasks: number;
  overdue_tasks: number;
  decisions: number;
  followups: number;
  followup_status_counts: Record<string, number>;
  meeting_status_counts: Record<string, number>;
  processing_job_status_counts: Record<string, number>;
}

export interface WeeklyMeetingCount {
  week_start: string;
  count: number;
}

export interface WeeklyDecisionCount {
  week_start: string;
  count: number;
}

export interface TopicTrendCount {
  topic: string;
  count: number;
}

export interface WeeklyTopicTrend {
  week_start: string;
  topics: TopicTrendCount[];
}

export interface AnalyticsTrends {
  decision_trends: WeeklyDecisionCount[];
  meeting_frequency: WeeklyMeetingCount[];
  topic_trends: WeeklyTopicTrend[];
}

export interface TaskCompletionTrends {
  available: boolean;
  reason?: string | null;
  weeks?: { week_start: string; count: number }[];
}

export interface UpcomingFollowup {
  id: string;
  meeting_id: string;
  subject: string;
  scheduled_at: string;
  status: "scheduled";
}

export interface PaginatedUpcomingFollowups {
  items: UpcomingFollowup[];
  pagination: { page: number; page_size: number; total: number; total_pages: number };
}
export type OverviewCategory = "meetings" | "open_tasks" | "completed_tasks" | "decisions";
export interface OverviewRecord {
  id: string; meeting_id: string; meeting_title: string; title: string; description: string | null;
  scheduled_at: string | null; processing_status: string | null; indexing_status: string | null; status: string | null;
  assignee_id: string | null; assignee_email: string | null; suggested_assignee_name: string | null; assignee_participant_name?: string | null; meeting_timezone?: string | null;
  due_at: string | null; completed_at: string | null; context: string | null; participants: string[]; created_at: string | null;
}
export interface AttentionFollowup {
  id: string; meeting_id: string; meeting_title: string; subject: string;
  status: "draft" | "scheduled" | "sent" | "failed"; delivery_uncertain: boolean;
  recipients_confirmed: boolean;
}
export interface OverviewRecordPage<T> { items: T[]; pagination: { page: number; page_size: number; total: number; total_pages: number } }

export interface RecurringBlockerEvidence {
  meeting_id: string;
  insight_id: string;
  title: string;
  description: string;
  insight_created_at: string;
}
export interface RecurringBlocker {
  group_id: string;
  description: string;
  meeting_count: number;
  evidence_count: number;
  evidence_truncated: boolean;
  evidence: RecurringBlockerEvidence[];
}
export interface RecurringBlockersResponse { recurring_blockers: RecurringBlocker[] }
export interface SpeakerCount { speaker: string; segment_count: number }
export interface MeetingSpeakerParticipation {
  meeting_id: string;
  transcript_id: string;
  segment_count: number;
  unknown_speaker_segment_count: number;
  speakers: SpeakerCount[];
  speakers_truncated: boolean;
}
export interface SpeakerParticipationResponse {
  total_transcripts: number;
  meetings: MeetingSpeakerParticipation[];
  truncated: boolean;
}

export const analyticsApi = {
  getOverview: () => apiClient.get<AnalyticsOverview>("analytics/overview"),
  getTrends: () => apiClient.get<AnalyticsTrends>("analytics/trends"),
  getTaskCompletionTrends: () => apiClient.get<TaskCompletionTrends>("analytics/task-completion-trends"),
  getRecurringBlockers: () => apiClient.get<RecurringBlockersResponse>("analytics/recurring-blockers"),
  getSpeakerParticipation: () => apiClient.get<SpeakerParticipationResponse>("analytics/speaker-participation?meetings_limit=50"),
  getUpcomingFollowups: () =>
    apiClient.get<PaginatedUpcomingFollowups>("analytics/upcoming-followups?page=1&page_size=5"),
  getOverviewRecords: (category: OverviewCategory, page = 1, pageSize = 10) =>
    apiClient.get<OverviewRecordPage<OverviewRecord>>(`analytics/overview-records/${category}?page=${page}&page_size=${pageSize}`),
  getAttentionFollowups: (page = 1, pageSize = 5) =>
    apiClient.get<OverviewRecordPage<AttentionFollowup>>(`analytics/followups-requiring-attention?page=${page}&page_size=${pageSize}`),
};
