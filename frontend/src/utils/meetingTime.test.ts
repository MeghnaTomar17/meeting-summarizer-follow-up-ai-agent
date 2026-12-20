import { describe, expect, it } from "vitest";
import { deadlineParts, formatDeadline, futureMeetingMessage, isDateOnlyDeadline, meetingInstant, meetingOccurrence } from "./meetingTime";

describe("meeting wall time", () => {
  it("uses the chosen zone including fractional offsets", () => {
    expect(meetingInstant("2026-12-19","10:00","Asia/Kolkata")).toBe("2026-12-19T04:30:00.000Z");
    expect(meetingInstant("","","UTC")).toBeUndefined();
  });
  it("rejects clock gaps, folds, invalid zones and incomplete schedules", () => {
    expect(() => meetingInstant("2026-03-08","02:30","America/New_York")).toThrow();
    expect(() => meetingInstant("2026-11-01","01:30","America/New_York")).toThrow();
    expect(() => meetingInstant("","","Nowhere/Here")).toThrow();
    expect(() => meetingInstant("","10:00","UTC")).toThrow();
  });
});

describe("meeting occurrence limits", () => {
  const now = Date.parse("2026-12-20T00:30:00Z");
  it("accepts all valid historical times, earlier today and exact equality", () => {
    for (const time of ["00:00", "23:59"]) {
      const value = meetingOccurrence("2026-12-19", time, "UTC", now);
      expect(value.error).toBeUndefined();
      expect(value.maxTime).toBeUndefined();
    }
    expect(meetingOccurrence("2026-12-20", "00:29", "UTC", now).error).toBeUndefined();
    expect(meetingOccurrence("2026-12-20", "06:00", "Asia/Kolkata", now).scheduled).toBe(new Date(now).toISOString());
  });
  it("recomputes the day across timezones and blocks future wall times", () => {
    const west = meetingOccurrence("2026-12-19", "16:31", "America/Los_Angeles", now);
    expect(west).toMatchObject({ maxDay: "2026-12-19", maxTime: "16:30", error: futureMeetingMessage });
    expect(meetingOccurrence("2026-12-20", "00:00", "America/Los_Angeles", now).error).toBe(futureMeetingMessage);
    expect(meetingOccurrence("2026-12-20", "00:00", "Asia/Kolkata", now).error).toBeUndefined();
    expect(meetingOccurrence("2026-12-21", "", "UTC", now).error).toBe(futureMeetingMessage);
  });
  it("rejects malformed manual entries without normalizing them", () => {
    expect(meetingOccurrence("2026-02-30", "10:30", "UTC", now).error).toBeTruthy();
    expect(meetingOccurrence("2026-01-01", "24:00", "UTC", now).error).toBeTruthy();
  });
});

describe("task deadline presentation", () => {
  it("recognises the date-only end-of-local-day convention and nothing else", () => {
    expect(isDateOnlyDeadline("2026-12-27T18:29:59.999999Z")).toBe(true);
    expect(isDateOnlyDeadline("2026-12-22T11:30:00Z")).toBe(false);
    expect(isDateOnlyDeadline("2026-12-22T11:30:59Z")).toBe(false);
    expect(isDateOnlyDeadline("not-a-date")).toBe(false);
  });
  it("shows a date-only deadline as a date in the meeting's zone, never as 11:59 PM", () => {
    const kolkata = formatDeadline("2026-12-27T18:29:59.999999Z", "Asia/Kolkata");
    expect(kolkata).toMatch(/27/);
    expect(kolkata).toMatch(/2026/);
    expect(kolkata).not.toMatch(/11:59|23:59|PM|GMT|IST/);
    // The same instant is already the next UTC day for a west-coast meeting.
    expect(formatDeadline("2026-12-23T07:59:59.999999Z", "America/Los_Angeles")).toMatch(/22/);
  });
  it("keeps an explicitly stated clock time and its zone", () => {
    const timed = formatDeadline("2026-12-22T11:30:00Z", "Asia/Kolkata");
    expect(timed).toMatch(/22/);
    expect(timed).toMatch(/5:00\s?PM/i);
  });
  it("returns nothing for no deadline, the raw value for garbage, and survives a bad zone", () => {
    expect(formatDeadline(null)).toBeNull();
    expect(formatDeadline("")).toBeNull();
    expect(formatDeadline("soon")).toBe("soon");
    expect(formatDeadline("2026-12-22T11:30:00Z", "Not/AZone")).toMatch(/2026/);
  });
});

describe("deadline editor prefill", () => {
  it("returns the meeting-local date and leaves the time empty for a date-only deadline", () => {
    expect(deadlineParts("2026-12-27T18:29:59.999999Z", "Asia/Kolkata")).toEqual({ day: "2026-12-27", time: "" });
    expect(deadlineParts("2026-12-23T07:59:59.999999Z", "America/Los_Angeles")).toEqual({ day: "2026-12-22", time: "" });
  });
  it("returns the stated local clock time otherwise", () => {
    expect(deadlineParts("2026-12-22T11:30:00Z", "Asia/Kolkata")).toEqual({ day: "2026-12-22", time: "17:00" });
  });
  it("returns null for nothing, garbage or an unknown zone", () => {
    expect(deadlineParts(null, "UTC")).toBeNull();
    expect(deadlineParts("soon", "UTC")).toBeNull();
    expect(deadlineParts("2026-12-22T11:30:00Z", "Not/AZone")).toBeNull();
  });
});
