import type { TranscriptInput, TranscriptSegment } from "../services/meetingApi";

export const MAX_TRANSCRIPT_FILE_BYTES = 1_048_576;
export const MAX_TRANSCRIPT_SEGMENTS = 5_000;
export const MAX_TRANSCRIPT_CHARACTERS = 100_000;
export const MAX_TRANSCRIPT_DURATION_MS = 24 * 60 * 60 * 1_000;

export class TranscriptFileError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "TranscriptFileError";
  }
}

type TranscriptFile = Pick<File, "name" | "size"> & { arrayBuffer?: () => Promise<ArrayBuffer> };

export async function parseTranscriptFile(
  file: TranscriptFile,
  fallbackLanguage = "en",
): Promise<TranscriptInput> {
  if (file.size === 0) throw new TranscriptFileError("The selected file is empty.");
  if (file.size > MAX_TRANSCRIPT_FILE_BYTES) {
    throw new TranscriptFileError(`Transcript files must be ${MAX_TRANSCRIPT_FILE_BYTES} bytes or smaller.`);
  }

  const extension = file.name.split(".").pop()?.toLowerCase();
  if (!extension || !["txt", "vtt", "srt", "json"].includes(extension)) {
    throw new TranscriptFileError("Choose a .txt, .vtt, .srt, or .json transcript file.");
  }

  let text: string;
  try {
    const bytes = file.arrayBuffer ? await file.arrayBuffer() : await readWithFileReader(file as File);
    text = new TextDecoder("utf-8", { fatal: true }).decode(bytes).replace(/^\uFEFF/, "");
  } catch {
    throw new TranscriptFileError("Transcript files must use valid UTF-8 encoding.");
  }

  let language = fallbackLanguage.trim() || "en";
  let segments: TranscriptSegment[];
  try {
    if (extension === "json") {
      const parsed: unknown = JSON.parse(text);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new TranscriptFileError("JSON transcripts must be an object with segments.");
      }
      const record = parsed as Record<string, unknown>;
      if (Object.keys(record).some((key) => key !== "language" && key !== "segments")) {
        throw new TranscriptFileError("JSON transcripts may contain only language and segments.");
      }
      if (record.language !== undefined) {
        if (typeof record.language !== "string" || !record.language.trim()) {
          throw new TranscriptFileError("Transcript language must be nonblank text.");
        }
        language = record.language.trim();
      }
      segments = validateSegments(record.segments);
    } else if (extension === "txt") {
      segments = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean)
        .map((line, index) => ({ index, speaker: null, text: line, start_ms: null, end_ms: null }));
    } else if (extension === "vtt") {
      segments = parseVtt(text);
    } else {
      segments = parseSrt(text);
    }
  } catch (error) {
    if (error instanceof TranscriptFileError) throw error;
    throw new TranscriptFileError(extension === "json" ? "JSON transcript is malformed." : `The .${extension} transcript is malformed.`);
  }

  return { language, segments: validateSegments(segments) };
}

function readWithFileReader(file: File): Promise<ArrayBuffer> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => reader.result instanceof ArrayBuffer
      ? resolve(reader.result)
      : reject(new Error("File reader returned no binary data."));
    reader.onerror = () => reject(reader.error ?? new Error("File read failed."));
    reader.readAsArrayBuffer(file);
  });
}

function validateSegments(value: unknown): TranscriptSegment[] {
  if (!Array.isArray(value) || value.length === 0) {
    throw new TranscriptFileError("Provide at least one transcript segment.");
  }
  if (value.length > MAX_TRANSCRIPT_SEGMENTS) {
    throw new TranscriptFileError(`Transcripts may contain at most ${MAX_TRANSCRIPT_SEGMENTS} segments.`);
  }
  const result: TranscriptSegment[] = [];
  let totalCharacters = 0;
  for (const candidate of value) {
    if (!candidate || typeof candidate !== "object" || Array.isArray(candidate)) {
      throw new TranscriptFileError("Each transcript segment must be an object.");
    }
    const item = candidate as Record<string, unknown>;
    if (Object.keys(item).some((key) => !["index", "speaker", "text", "start_ms", "end_ms"].includes(key))) {
      throw new TranscriptFileError("Transcript segments contain an unsupported field.");
    }
    if (!Number.isSafeInteger(item.index) || (item.index as number) < 0 || typeof item.text !== "string" || !item.text.trim()) {
      throw new TranscriptFileError("Each segment needs a nonnegative integer index and nonblank text.");
    }
    if (item.speaker !== undefined && item.speaker !== null && typeof item.speaker !== "string") {
      throw new TranscriptFileError("Segment speaker must be text or null.");
    }
    const start = readTime(item.start_ms, "start_ms");
    const end = readTime(item.end_ms, "end_ms");
    if (start !== null && end !== null && end < start) {
      throw new TranscriptFileError("A segment end time cannot precede its start time.");
    }
    if ((start ?? end ?? 0) > MAX_TRANSCRIPT_DURATION_MS || (end ?? start ?? 0) > MAX_TRANSCRIPT_DURATION_MS) {
      throw new TranscriptFileError("Transcript cue times cannot exceed 24 hours.");
    }
    totalCharacters += [...item.text].length;
    if (totalCharacters > MAX_TRANSCRIPT_CHARACTERS) {
      throw new TranscriptFileError(`Transcript text exceeds ${MAX_TRANSCRIPT_CHARACTERS} characters.`);
    }
    result.push({
      index: item.index as number,
      speaker: (item.speaker as string | null | undefined) ?? null,
      text: item.text,
      start_ms: start,
      end_ms: end,
    });
  }
  if (result.some((segment, position) => segment.index !== position)) {
    throw new TranscriptFileError("Transcript segment indexes must be unique and ordered from zero.");
  }
  return result;
}

function readTime(value: unknown, field: string): number | null {
  if (value === undefined || value === null) return null;
  if (!Number.isSafeInteger(value) || (value as number) < 0) {
    throw new TranscriptFileError(`Segment ${field} must be a nonnegative integer or null.`);
  }
  return value as number;
}

function parseVtt(text: string): TranscriptSegment[] {
  const lines = text.replace(/\r\n?/g, "\n").split("\n");
  if (!/^WEBVTT(?:\s|$)/.test(lines[0] ?? "")) throw new TranscriptFileError("WebVTT files must start with WEBVTT.");
  const remaining = lines.slice(1);
  const headerBoundary = remaining.findIndex((line) => !line.trim());
  const blocks = splitBlocks(headerBoundary < 0 ? [] : remaining.slice(headerBoundary + 1));
  return blocks.map((block, index) => {
    if (/^(NOTE|STYLE|REGION)(?:\s|$)/.test(block[0] ?? "")) {
      throw new TranscriptFileError("WebVTT NOTE, STYLE, and REGION blocks are not supported.");
    }
    const timingIndex = block.findIndex((line) => line.includes("-->"));
    if (timingIndex < 0 || timingIndex + 1 >= block.length || timingIndex > 1) {
      throw new TranscriptFileError("WebVTT cue block is malformed.");
    }
    const times = parseTiming(block[timingIndex], ".");
    const body = block.slice(timingIndex + 1).join("\n");
    const voices = [...body.matchAll(/<v(?:\.[^\s>]+)*\s+([^>]+)>/gi)].map((match) => match[1].trim());
    const speaker = voices.length > 0 && voices.every((voice) => voice === voices[0]) ? voices[0] : null;
    const cueText = decodeText(stripCueMarkup(body)).trim();
    return { index, speaker, text: cueText, start_ms: times.start, end_ms: times.end };
  });
}

function parseSrt(text: string): TranscriptSegment[] {
  return splitBlocks(text.replace(/\r\n?/g, "\n").split("\n")).map((block, index) => {
    const timingIndex = block[0]?.includes("-->") ? 0 : 1;
    if (timingIndex >= block.length || timingIndex > 1 || timingIndex + 1 >= block.length) {
      throw new TranscriptFileError("SRT cue block is malformed.");
    }
    if (timingIndex === 1 && !/^\d+$/.test(block[0])) {
      throw new TranscriptFileError("SRT cue identifiers must be numeric when present.");
    }
    const times = parseTiming(block[timingIndex], ",");
    const cueText = decodeText(stripCueMarkup(block.slice(timingIndex + 1).join("\n"))).trim();
    return { index, speaker: null, text: cueText, start_ms: times.start, end_ms: times.end };
  });
}

function parseTiming(line: string, decimalSeparator: "." | ","): { start: number; end: number } {
  const [rawStart, rawEndWithSettings, ...extra] = line.split("-->");
  if (extra.length > 0 || rawStart === undefined || rawEndWithSettings === undefined) {
    throw new TranscriptFileError("Transcript cue timing is malformed.");
  }
  const rawEnd = rawEndWithSettings.trim().split(/\s+/)[0];
  const start = timestampToMilliseconds(rawStart.trim(), decimalSeparator);
  const end = timestampToMilliseconds(rawEnd, decimalSeparator);
  if (end < start) throw new TranscriptFileError("A cue end time cannot precede its start time.");
  return { start, end };
}

function timestampToMilliseconds(value: string, separator: "." | ","): number {
  const escaped = separator === "." ? "\\." : ",";
  const match = new RegExp(`^(?:(\\d{2}):)?(\\d{2}):(\\d{2})${escaped}(\\d{3})$`).exec(value);
  if (!match) throw new TranscriptFileError("Transcript cue timestamp is malformed.");
  const hours = Number(match[1] ?? 0);
  const minutes = Number(match[2]);
  const seconds = Number(match[3]);
  const milliseconds = Number(match[4]);
  if (minutes > 59 || seconds > 59) throw new TranscriptFileError("Transcript cue timestamp is out of range.");
  const total = (((hours * 60 + minutes) * 60) + seconds) * 1_000 + milliseconds;
  if (total > MAX_TRANSCRIPT_DURATION_MS) throw new TranscriptFileError("Transcript cue times cannot exceed 24 hours.");
  return total;
}

function splitBlocks(lines: string[]): string[][] {
  const result: string[][] = [];
  let current: string[] = [];
  for (const line of lines) {
    if (!line.trim()) {
      if (current.length) result.push(current);
      current = [];
    } else current.push(line);
  }
  if (current.length) result.push(current);
  return result;
}

function decodeText(value: string): string {
  const entities: Record<string, string> = { amp: "&", apos: "'", gt: ">", lt: "<", nbsp: " ", quot: '"' };
  return value.replace(/&(#x[\da-f]+|#\d+|[a-z]+);/gi, (entity, reference: string) => {
    if (reference.startsWith("#")) {
      const codePoint = reference[1]?.toLowerCase() === "x"
        ? Number.parseInt(reference.slice(2), 16)
        : Number.parseInt(reference.slice(1), 10);
      if (!Number.isInteger(codePoint) || codePoint < 0 || codePoint > 0x10ffff || (codePoint >= 0xd800 && codePoint <= 0xdfff)) return "�";
      return String.fromCodePoint(codePoint);
    }
    return entities[reference.toLowerCase()] ?? entity;
  });
}

function stripCueMarkup(value: string): string {
  return value
    .replace(/<br\s*\/?\s*>/gi, "\n")
    .replace(/<\/?(?:b|i|u|s|ruby|rt|font)\b[^>]*>/gi, "")
    .replace(/<\/?c(?:\.[\w-]+)*>/gi, "")
    .replace(/<v(?:\.[\w-]+)*\s+[^>]*>|<\/v>/gi, "")
    .replace(/<lang\s+[^>]*>|<\/lang>/gi, "")
    .replace(/<\d{2}:\d{2}(?::\d{2})?\.\d{3}>/g, "");
}
