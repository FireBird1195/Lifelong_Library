"""Video and audio transcripts: SubRip (.srt) and WebVTT (.vtt) captions.

A caption file is a list of **cues**: a few words, a start time and an end time. One cue
is too short to be a useful result ("and that's why"), so cues are grouped, whole, into
**parts** of about a minute of speech (``PART_CHARS``), like the sections of an e-book.
Each part keeps the time it starts and ends, so a result says where to play from:

    part 7, at 12:34-13:40

What the parser cleans up:

* **Markup:** ``<i>``, ``<b>``, ``<c.colour>``, karaoke timestamps (``<00:01:02.500>``) and
  HTML entities become plain text.
* **Speakers:** a WebVTT voice tag (``<v Ada Lovelace>``) becomes ``Ada Lovelace:`` at the
  start of a line when the speaker changes, and the part's label names who speaks in it.
* **Rolling captions:** automatic captions (YouTube's, for one) repeat each line in the
  next cue as the text scrolls. A line identical to the one just before it is dropped, so
  every sentence appears once.
* **Blocks that are not speech:** WebVTT ``NOTE``, ``STYLE`` and ``REGION`` blocks.

Only the standard library is used. Timings that are malformed, run backwards, or end
before they start are refused with the cue that has them, rather than guessed.
"""

import html
import re
from pathlib import Path

from . import ParsedBlock, ParseResult, UnreadableFile

PARSER_VERSION = "1"
PART_CHARS = 900  # about a minute of speech at ordinary pace
MAX_FILE_BYTES = 50_000_000
TIMING = re.compile(
    r"^\s*(?P<start>(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*"
    r"(?P<end>(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})(?:\s+.*)?$"
)
VOICE = re.compile(r"<v(?:\.[^\s>]*)?\s+([^>]+)>")
TAG = re.compile(r"<[^>]*>")


def to_ms(stamp: str) -> int:
    """'01:02:03,456' or '02:03.456' -> milliseconds."""
    clock, _, fraction = stamp.replace(",", ".").partition(".")
    parts = [int(p) for p in clock.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    hours, minutes, seconds = parts
    if minutes > 59 or seconds > 59:
        raise ValueError(stamp)
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + int(fraction.ljust(3, "0")[:3])


def clock(ms: int) -> str:
    """Milliseconds -> '1:02:03' or '12:34', the way video players show time."""
    seconds = ms // 1000
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def _cues(text: str) -> list[tuple[int, int, str | None, list[str]]]:
    """(start_ms, end_ms, speaker, lines) for every cue, in file order."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    cues = []
    for chunk in re.split(r"\n\s*\n", text):
        lines = [line for line in chunk.split("\n") if line.strip()]
        if not lines:
            continue
        first = lines[0].strip()
        if first.startswith("WEBVTT") or first.split(" ")[0] in {"NOTE", "STYLE", "REGION"}:
            continue
        at = next((i for i, line in enumerate(lines[:2]) if "-->" in line), None)
        if at is None:
            continue  # a stray line between cues, not speech
        found = TIMING.match(lines[at])
        if not found:
            raise UnreadableFile(f"a cue's timing is not readable: {lines[at].strip()[:80]!r}")
        try:
            start, end = to_ms(found["start"]), to_ms(found["end"])
        except ValueError as exc:
            raise UnreadableFile(f"a cue's timing is not readable: {exc}") from exc
        if end <= start:
            raise UnreadableFile(f"a cue ends before it starts: {lines[at].strip()[:80]!r}")
        speaker, spoken = None, []
        for line in lines[at + 1 :]:
            voice = VOICE.search(line)
            if voice:
                speaker = " ".join(voice.group(1).split())
            clean = " ".join(html.unescape(TAG.sub("", line)).split())
            if clean:
                spoken.append(clean)
        if spoken:
            cues.append((start, end, speaker, spoken))
    return cues


def parse_captions(path: Path) -> ParseResult:
    path = Path(path)
    if path.stat().st_size > MAX_FILE_BYTES:
        raise UnreadableFile(f"{path.name} is larger than any caption file should be")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    cues = _cues(text)
    if not cues:
        raise UnreadableFile(f"{path.name} has no captions with timings")

    blocks: list[ParsedBlock] = []
    part: list[str] = []
    speakers: list[str] = []
    start = end = 0
    last_line, last_speaker, length = None, None, 0

    def close() -> None:
        nonlocal part, speakers, length
        if not part:
            return
        who = f", {', '.join(speakers)}" if speakers else ""
        blocks.append(
            ParsedBlock(
                seq=len(blocks) + 1,
                kind="cue",
                text="\n".join(part),
                file_page=len(blocks) + 1,
                printed_label=f"{clock(start)}-{clock(end)}{who}",
                start_ms=start,
                end_ms=end,
            )
        )
        part, speakers, length = [], [], 0

    previous_end = 0
    for cue_start, cue_end, speaker, lines in cues:
        if cue_start < previous_end - 60_000:
            raise UnreadableFile("the cues are out of order by more than a minute")
        previous_end = max(previous_end, cue_end)
        fresh = [line for line in lines if line != last_line]
        if lines:
            last_line = lines[-1]
        if not fresh:
            end = max(end, cue_end)  # a rolling repeat: it only extends the time
            continue
        if part and length + sum(len(f) + 1 for f in fresh) > PART_CHARS:
            close()
        if not part:
            start = cue_start
            last_speaker = None
        end = max(end if part else cue_start, cue_end)
        if speaker and speaker != last_speaker:
            part.append(f"{speaker}: {' '.join(fresh)}")
            last_speaker = speaker
            if speaker not in speakers:
                speakers.append(speaker)
        elif part:
            part[-1] = f"{part[-1]} {' '.join(fresh)}"
        else:
            part.append(" ".join(fresh))
        length += sum(len(f) + 1 for f in fresh)
    close()

    return ParseResult(
        parser="captions",
        parser_version=PARSER_VERSION,
        options={"block": "part", "part_chars": PART_CHARS},
        blocks=blocks,
        title=None,  # a caption file has no title inside; the archive uses the file name
        report={
            "pages": len(blocks),
            "unit": "part",
            "cues": len(cues),
            "duration_ms": max(c[1] for c in cues),
            "speakers": sorted({c[2] for c in cues if c[2]}),
            "status": "ready",
        },
    )
