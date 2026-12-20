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

export const localZone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
export const zones = Array.from(new Set([localZone, "UTC", "Asia/Kolkata", ...(Intl.supportedValuesOf?.("timeZone") ?? [])]));
const names = new Intl.DisplayNames(["en"], { type: "language" });
export const languages = "en hi bn ta te mr kn ml gu pa ur or as ne si zh ja ko es fr de pt it ar ru nl id vi tr th sw pl sv uk fa he ms fil ro cs el hu da fi no".split(" ").map(code => ({ code, label: names.of(code) ?? code }));
