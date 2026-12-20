function wallClock(zone: string) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: zone || undefined, year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });
}

// Convert a wall clock in the selected IANA zone without using the device offset.
// Two adjacent days cover both offsets around a daylight-saving transition.
export function meetingInstant(day: string, time: string, zone: string, formatter = wallClock(zone)) {
  if (!day && !time) return undefined;
  if (!day || !time) throw new Error("Select both a date and a time, or leave both empty.");
  const stamp = day + "T" + time + ":00Z";
  const wall = Date.parse(stamp);
  if (!Number.isFinite(wall) || new Date(wall).toISOString().slice(0, 16) !== day + "T" + time) {
    throw new Error("Enter a valid meeting date and time.");
  }
  function clock(instant: number) {
    const parts = Object.fromEntries(formatter.formatToParts(instant).map(({ type, value }) => [type, Number(value)]));
    return Date.UTC(parts.year, parts.month - 1, parts.day, parts.hour, parts.minute);
  }
  const matches = new Set<number>();
  for (const delta of [-86400000, 0, 86400000]) {
    const sample = wall + delta;
    const utc = wall - (clock(sample) - sample);
    if (clock(utc) === wall) matches.add(utc);
  }
  if (matches.size !== 1) throw new Error("This local time is skipped or repeated by a clock change. Choose another time.");
  return new Date([...matches][0]).toISOString();
}

export const futureMeetingMessage = "Meeting date and time cannot be in the future.";

export function meetingOccurrence(day: string, time: string, zone: string, now = Date.now()) {
  let maxDay: string | undefined;
  let maxTime: string | undefined;
  try {
    const formatter = wallClock(zone);
    const parts = Object.fromEntries(formatter.formatToParts(now).map(({ type, value }) => [type, value]));
    maxDay = [parts.year, parts.month, parts.day].join("-");
    if (day === maxDay) maxTime = parts.hour + ":" + parts.minute;
    if (day > maxDay) return { maxDay, maxTime, error: futureMeetingMessage };
    const scheduled = meetingInstant(day, time, zone, formatter);
    if (scheduled && Date.parse(scheduled) > now) return { maxDay, maxTime, error: futureMeetingMessage };
    return { maxDay, maxTime, scheduled };
  } catch (reason) {
    return { maxDay, maxTime, error: reason instanceof RangeError ? "Choose a valid IANA timezone." : (reason as Error).message };
  }
}

// Backend convention: a deadline with no stated clock time is stored as the last
// microsecond of its local day (…:59:59.999999). Real stated times never use it.
export function isDateOnlyDeadline(value: string): boolean {
  const instant = new Date(value);
  return !Number.isNaN(instant.getTime()) && instant.getUTCSeconds() === 59 && instant.getUTCMilliseconds() === 999;
}

// Show date-only deadlines as a date (never as an invented 11:59 PM) and format in
// the meeting's own zone when known, so the calendar day matches what was agreed.
export function formatDeadline(value: string | null | undefined, zone?: string | null): string | null {
  if (!value) return null;
  const instant = new Date(value);
  if (Number.isNaN(instant.getTime())) return value;
  const options: Intl.DateTimeFormatOptions = isDateOnlyDeadline(value)
    ? { year: "numeric", month: "short", day: "numeric" }
    : { year: "numeric", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZoneName: "short" };
  try {
    return new Intl.DateTimeFormat(undefined, { ...options, timeZone: zone || undefined }).format(instant);
  } catch {
    return new Intl.DateTimeFormat(undefined, options).format(instant);
  }
}

// The deadline as the meeting-local date (and clock time, unless it is date-only),
// for prefilling an editor. Returns null for a missing or unreadable value.
export function deadlineParts(value: string | null | undefined, zone: string): { day: string; time: string } | null {
  if (!value) return null;
  const instant = new Date(value);
  if (Number.isNaN(instant.getTime())) return null;
  try {
    const parts = Object.fromEntries(new Intl.DateTimeFormat("en-GB", {
      timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
    }).formatToParts(instant).map(({ type, value: part }) => [type, part]));
    return { day: `${parts.year}-${parts.month}-${parts.day}`, time: isDateOnlyDeadline(value) ? "" : `${parts.hour}:${parts.minute}` };
  } catch {
    return null;
  }
}

export const localZone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
export const zones = Array.from(new Set([localZone, "UTC", "Asia/Kolkata", ...(Intl.supportedValuesOf?.("timeZone") ?? [])]));
const names = new Intl.DisplayNames(["en"], { type: "language" });
export const languages = "en hi bn ta te mr kn ml gu pa ur or as ne si zh ja ko es fr de pt it ar ru nl id vi tr th sw pl sv uk fa he ms fil ro cs el hu da fi no".split(" ").map(code => ({ code, label: names.of(code) ?? code }));
