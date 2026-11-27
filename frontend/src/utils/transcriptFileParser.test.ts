import { describe, expect, it, vi } from "vitest";
import {
  MAX_TRANSCRIPT_CHARACTERS,
  MAX_TRANSCRIPT_FILE_BYTES,
  MAX_TRANSCRIPT_SEGMENTS,
  parseTranscriptFile,
} from "./transcriptFileParser";

function file(name: string, content: string | Uint8Array): File {
  return new File([content], name, { type: "application/octet-stream" });
}

describe("parseTranscriptFile", () => {
  it("parses UTF-8 text into ordered segments and trims blank lines", async () => {
    await expect(parseTranscriptFile(file("notes.TXT", "  First line  \r\n\r\nSecond line\n"), "hi"))
      .resolves.toEqual({
        language: "hi",
        segments: [
          { index: 0, speaker: null, text: "First line", start_ms: null, end_ms: null },
          { index: 1, speaker: null, text: "Second line", start_ms: null, end_ms: null },
        ],
      });
  });

  it("accepts an optional UTF-8 BOM", async () => {
    await expect(parseTranscriptFile(file("bom.txt", "\uFEFFFirst sentence.")))
      .resolves.toMatchObject({ segments: [{ index: 0, text: "First sentence." }] });
  });

  it("parses strict JSON transcript payloads and preserves timestamps", async () => {
    await expect(parseTranscriptFile(file("meeting.json", JSON.stringify({
      language: "en", segments: [{ index: 0, speaker: null, text: "Hello", start_ms: 0, end_ms: 1500 }],
    }))).then((value) => value.segments[0])).resolves.toEqual({
      index: 0, speaker: null, text: "Hello", start_ms: 0, end_ms: 1500,
    });
  });

  it("parses SRT cue timing and text", async () => {
    const result = await parseTranscriptFile(file("captions.srt", "1\r\n00:00:01,250 --> 00:00:03,000\r\nHello <i>there</i>.\r\n\r\n2\r\n00:00:04,000 --> 00:00:05,000\r\nNext cue."));
    expect(result.segments).toEqual([
      { index: 0, speaker: null, text: "Hello there.", start_ms: 1250, end_ms: 3000 },
      { index: 1, speaker: null, text: "Next cue.", start_ms: 4000, end_ms: 5000 },
    ]);
  });

  it("preserves unknown angle-bracket text instead of silently dropping it", async () => {
    const result = await parseTranscriptFile(file("literal.vtt", "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nKeep <custom> text."));
    expect(result.segments[0].text).toBe("Keep <custom> text.");
  });

  it("parses WebVTT cue timing, entity text, and voice labels", async () => {
    const result = await parseTranscriptFile(file("captions.vtt", "WEBVTT - title\r\nKind: captions\r\n\r\ncue-1\r\n00:00:01.000 --> 00:00:02.500 align:start\r\n<v Morgan>Ship &amp; verify.</v>"));
    expect(result.segments).toEqual([
      { index: 0, speaker: "Morgan", text: "Ship & verify.", start_ms: 1000, end_ms: 2500 },
    ]);
  });

  it("rejects unsupported extensions, invalid UTF-8, malformed JSON, and malformed cue files", async () => {
    await expect(parseTranscriptFile(file("notes.docx", "x"))).rejects.toThrow(/\.txt, \.vtt, \.srt, or \.json/);
    await expect(parseTranscriptFile(file("notes.txt", new Uint8Array([0xff, 0xfe])))).rejects.toThrow(/UTF-8/);
    await expect(parseTranscriptFile(file("notes.json", "{"))).rejects.toThrow(/JSON transcript is malformed/);
    await expect(parseTranscriptFile(file("notes.vtt", "WEBVTT\n\n00:00:01.000 --> nope\nhello"))).rejects.toThrow(/timestamp|malformed/i);
    await expect(parseTranscriptFile(file("notes.srt", "not a cue\ntext"))).rejects.toThrow(/SRT cue/);
  });

  it("rejects empty content, files over the byte limit, and empty parsed transcripts", async () => {
    await expect(parseTranscriptFile(file("empty.txt", ""))).rejects.toThrow(/empty/);
    const tooLarge = { name: "large.txt", size: MAX_TRANSCRIPT_FILE_BYTES + 1, arrayBuffer: vi.fn() };
    await expect(parseTranscriptFile(tooLarge)).rejects.toThrow(/bytes or smaller/);
    expect(tooLarge.arrayBuffer).not.toHaveBeenCalled();
    await expect(parseTranscriptFile(file("blank.txt", " \n\t\n"))).rejects.toThrow(/at least one/);
  });

  it("enforces character, segment, and cue-duration bounds", async () => {
    await expect(parseTranscriptFile(file("large.txt", "x".repeat(MAX_TRANSCRIPT_CHARACTERS + 1))))
      .rejects.toThrow(/characters/);
    const tooMany = Array.from({ length: MAX_TRANSCRIPT_SEGMENTS + 1 }, (_, index) => ({ index, text: "x" }));
    await expect(parseTranscriptFile(file("too-many.json", JSON.stringify({ segments: tooMany }))))
      .rejects.toThrow(/at most/);
    await expect(parseTranscriptFile(file("long.vtt", `WEBVTT\n\n00:00:00.000 --> 24:00:00.001\nLong cue`)))
      .rejects.toThrow(/24 hours/);
  });
});
