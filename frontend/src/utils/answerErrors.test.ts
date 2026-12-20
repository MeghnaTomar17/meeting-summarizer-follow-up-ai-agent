import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "./apiClient";
import { describeAnswerError, isExactNoTaskAnswer, isIndexingFailedNotice, isProcessingNotice, isUsableAnswer } from "./answerErrors";
import { combineSignals } from "../services/crossMeetingApi";

const cited = { source_type: "task", record_id: "t", meeting_id: "m", start_ms: null, end_ms: null };

describe("answer validity", () => {
  it("accepts a cited answer, an abstention, and only the exact no-task result without citations", () => {
    expect(isUsableAnswer({ answer: "Priya.", insufficient_evidence: false, citations: [cited] })).toBe(true);
    expect(isUsableAnswer({ answer: "Not enough.", insufficient_evidence: true, citations: [] })).toBe(true);
    expect(isUsableAnswer({ answer: "No tasks due on 30 Dec 2026 were found in your meetings.", insufficient_evidence: false, citations: [] })).toBe(true);
    expect(isUsableAnswer({ answer: "No tasks that are cancelled were found in this meeting.", insufficient_evidence: false, citations: [] })).toBe(true);
  });
  it("rejects an uncited claim, a fake no-task sentence, and malformed shapes", () => {
    expect(isUsableAnswer({ answer: "Priya owns it.", insufficient_evidence: false, citations: [] })).toBe(false);
    expect(isUsableAnswer({ answer: "No tasks were found. Also Priya owns it.", insufficient_evidence: false, citations: [] })).toBe(false);
    expect(isUsableAnswer({ answer: 5, insufficient_evidence: false, citations: [cited] })).toBe(false);
    expect(isUsableAnswer({ answer: "x", insufficient_evidence: "no", citations: [] })).toBe(false);
    expect(isUsableAnswer({ answer: "x", insufficient_evidence: false })).toBe(false);
    expect(isUsableAnswer(null)).toBe(false);
    expect(isExactNoTaskAnswer("No tasks due on 1 Jan 2027 were found in your meetings.")).toBe(true);
    expect(isExactNoTaskAnswer("No tasks due on 1 Jan 2027 were found in your meetings. Priya.")).toBe(false);
  });
  it("recognises the gateway notices", () => {
    expect(isProcessingNotice("This meeting is still being processed. Ask again once processing and indexing have finished.")).toBe(true);
    expect(isIndexingFailedNotice("This meeting's transcript could not be indexed, so it cannot be searched yet.")).toBe(true);
    expect(isProcessingNotice("Priya.")).toBe(false);
  });
  it("maps errors without leaking details", () => {
    expect(describeAnswerError(new ApiError("x", 403))).toMatch(/sign in/);
    expect(describeAnswerError(new ApiError("x", 404))).toMatch(/no longer available/);
    expect(describeAnswerError(new ApiError("SQL secret", 500, "WEIRD"))).not.toMatch(/secret/);
  });
});

describe("combineSignals", () => {
  afterEach(() => { vi.unstubAllGlobals(); });
  it("aborts when either source aborts, with or without AbortSignal.any", () => {
    for (const withAny of [true, false]) {
      if (!withAny) vi.stubGlobal("AbortSignal", Object.assign(function AbortSignalShim() {}, { timeout: AbortSignal.timeout }));
      const a = new AbortController(); const b = new AbortController();
      const joined = combineSignals(a.signal, b.signal);
      expect(joined.aborted).toBe(false);
      b.abort();
      expect(joined.aborted).toBe(true);
      vi.unstubAllGlobals();
    }
  });
  it("is already aborted if a source already was", () => {
    const done = new AbortController(); done.abort();
    expect(combineSignals(new AbortController().signal, done.signal).aborted).toBe(true);
  });
});
