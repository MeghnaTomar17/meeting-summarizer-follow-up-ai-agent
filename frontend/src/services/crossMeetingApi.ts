import { apiClient } from "../utils/apiClient";
import type { SemanticSearchResponse } from "./searchApi";

export interface Page<T> { items: T[]; pagination: { page: number; page_size: number; total: number; total_pages: number } }
export interface CrossMeetingQuery { since?: string | null; until?: string | null; task_filter: "all" | "unresolved" | "overdue"; page: number; page_size: number }
export interface CrossMeetingRecord { id: string; title: string; description: string | null; scheduled_at: string | null; created_at: string }
export interface CrossMeetingTask { id: string; meeting_id: string; title: string; description: string | null; status: string; due_at: string | null; created_at: string }
export interface CrossMeetingDecision { id: string; meeting_id: string; statement: string; context: string | null; participants: string[]; created_at: string }
export interface CrossMeetingInsight { id: string; meeting_id: string; category: string; title: string; description: string; created_at: string }
export interface CrossMeetingEvidenceResponse {
  structured: { meetings: Page<CrossMeetingRecord>; tasks: Page<CrossMeetingTask>; decisions: Page<CrossMeetingDecision>; insights: Page<CrossMeetingInsight> };
  semantic: SemanticSearchResponse;
}

export interface CrossMeetingAnswer {
  answer: string;
  insufficient_evidence: boolean;
  citations: { source_type: string; record_id: string; meeting_id: string; start_ms: number | null; end_ms: number | null }[];
}

// Aborts when either signal does. Uses AbortSignal.any where it exists, otherwise forwards both by hand
// so a Cancel is never silently dropped.
export function combineSignals(first: AbortSignal, second: AbortSignal): AbortSignal {
  if (typeof AbortSignal.any === "function") return AbortSignal.any([first, second]);
  const joined = new AbortController();
  for (const source of [first, second]) {
    if (source.aborted) { joined.abort(source.reason); break; }
    source.addEventListener("abort", () => joined.abort(source.reason), { once: true });
  }
  return joined.signal;
}

export const crossMeetingApi = {
  // ``meetingId`` restricts the answer to exactly that meeting; the server enforces it.
  answer: (question: string, meetingId?: string, cancel?: AbortSignal) => {
    const timeout = AbortSignal.timeout(import.meta.env.VITE_TASK06_LONG_ANSWER === "1" ? 1_020_000 : 215_000);
    const signal = cancel ? combineSignals(timeout, cancel) : timeout;
    return apiClient.post<CrossMeetingAnswer>("intelligence/questions", meetingId ? { question, meeting_id: meetingId } : { question }, { signal });
  },
  retrieveEvidence: (query: string) => apiClient.post<CrossMeetingEvidenceResponse>("intelligence/evidence", {
    semantic: { query, top_k: 10 },
    structured: { task_filter: "all", page: 1, page_size: 25 },
  }),
};
