import { describe, expect, it } from "vitest";
import { futureMeetingMessage, meetingInstant, meetingOccurrence } from "./meetingTime";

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
