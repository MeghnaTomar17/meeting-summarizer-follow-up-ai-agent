import { ApiError } from "./apiClient";

// Answer generation is a local-model feature and is off by default. It is turned on only by an explicit,
// build-time decision: `VITE_ANSWERS_ENABLED=1` in any build (the production switch, baked into the bundle),
// or the older `VITE_LOCAL_ANSWERS=1` for a dev server. The flag only reveals the UI; the answer endpoints
// still require sign-in and enforce owner and meeting scope on the server, so nothing here widens access.
export const answersEnabled = (): boolean =>
  import.meta.env.VITE_ANSWERS_ENABLED === "1" || (import.meta.env.DEV && import.meta.env.VITE_LOCAL_ANSWERS === "1");

const reasons: Record<string, string> = {
  ANSWER_TOKEN_BUDGET_EXCEEDED: "The evidence exceeds the verified context. Narrow the question.",
  ANSWER_TOKEN_BUDGET_UNVERIFIED: "Runtime or token verification failed. Check local diagnostics.",
  ANSWER_MALFORMED_OUTPUT: "The answer or citations failed validation. Review the sources before retrying.",
  CLIENT_TIMEOUT: "The request timed out. Check local diagnostics before retrying.",
  ANSWER_PROVIDER_TIMEOUT: "Local inference timed out. Wait for processing to finish before retrying.",
  ANSWER_PROVIDER_REJECTED: "The model rejected this request. Check local diagnostics.",
  ANSWER_INTERNAL_AUTH: "Internal service authorization failed. Check local diagnostics.",
  ANSWER_PROVIDER_NOT_CONFIGURED: "Configure the local model provider before retrying.",
};

export function describeAnswerError(error: unknown): string {
  if (error instanceof ApiError && [401, 403].includes(error.status)) return "Check your account and sign in again.";
  if (error instanceof ApiError && error.status === 404) return "This meeting is no longer available.";
  return (error instanceof ApiError && reasons[error.code]) || "Local inference is unavailable. Check diagnostics before retrying.";
}

export interface AnswerLike { answer?: unknown; insufficient_evidence?: unknown; citations?: unknown }

// The one answer without citations that is valid: an exhaustive "no matching task" result computed from the
// database (it cites nothing because nothing matched). Anything else supported must cite its sources.
export const isExactNoTaskAnswer = (answer: string): boolean => /^No tasks .+ were found in (?:your meetings|this meeting)\.$/.test(answer);

export function isUsableAnswer(result: AnswerLike | null | undefined): boolean {
  if (typeof result?.answer !== "string" || typeof result.insufficient_evidence !== "boolean" || !Array.isArray(result.citations)) return false;
  return result.insufficient_evidence || result.citations.length > 0 || isExactNoTaskAnswer(result.answer);
}

// Gateway notices for a scoped meeting that cannot be searched yet (not a "not found").
export const isProcessingNotice = (answer: string): boolean => answer.startsWith("This meeting is still being processed");
export const isStaleNotice = (answer: string): boolean => answer.startsWith("A transcript changed while this answer was being prepared");
export const isIndexingFailedNotice = (answer: string): boolean => answer.startsWith("This meeting's transcript could not be indexed");
