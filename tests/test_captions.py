"""Transcripts (SRT and WebVTT): cues grouped into timed parts, cleaned, and citable.

Every caption file here is written by the test from invented speech.
"""

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from lifelong import anchors
from lifelong import search as searching
from lifelong.parsers import UnreadableFile, captions

SRT = """1
00:00:01,000 --> 00:00:04,000
Welcome to the garden talk.

2
00:00:04,500 --> 00:00:08,250
<i>Healthy soil</i> grows healthy plants,
so feed the soil and not the plant.

3
00:12:34,000 --> 00:12:40,000
Water deeply once a week &amp; let roots grow down.
"""

VTT = """WEBVTT
Kind: captions

NOTE invented for a test

STYLE
::cue { color: yellow }

intro
00:01.000 --> 00:03.000 align:start position:10%
<v Ada Gardener>Compost is dark and crumbly.

00:03.000 --> 00:06.000
<v Ada Gardener>It smells like a forest floor.

00:06.500 --> 00:09.000
<v.loud Ben Rootes>Then the worms <c.green>have</c> done their work.
"""

# Automatic captions repeat each line in the next cue as the text scrolls.
ROLLING = """WEBVTT

00:00:01.000 --> 00:00:03.000
sow seeds at a depth of

00:00:03.000 --> 00:00:03.010
sow seeds at a depth of

00:00:03.010 --> 00:00:05.000
sow seeds at a depth of
about<00:00:03.500><c> twice</c><00:00:04.000><c> their</c> width

00:00:05.000 --> 00:00:07.000
about twice their width
and keep the surface moist
"""


def write(tmp_path: Path, name: str, text: str, encoding: str = "utf-8") -> Path:
    path = tmp_path / name
    path.write_bytes(text.encode(encoding))
    return path


# ---- reading ------------------------------------------------------------------------------


def test_an_srt_becomes_timed_parts_and_imports_as_a_talk(lib, tmp_path):
    receipt = lib.add_file(write(tmp_path, "Garden Talk.srt", SRT))
    assert receipt.status == "ready" and receipt.unit == "part"
    work = lib.conn.execute("SELECT title, kind FROM work").fetchone()
    assert work["title"] == "Garden Talk" and work["kind"] == "talk"
    block = lib.conn.execute("SELECT * FROM block").fetchone()
    assert block["kind"] == "cue" and block["start_ms"] == 1000 and block["end_ms"] == 760_000
    assert block["printed_label"] == "0:01-12:40"
    assert block["text"] == (
        "Welcome to the garden talk. Healthy soil grows healthy plants, so feed the soil"
        " and not the plant. Water deeply once a week & let roots grow down."
    )


def test_webvtt_headers_notes_styles_and_cue_settings_are_not_speech(tmp_path):
    result = captions.parse_captions(write(tmp_path, "t.vtt", VTT))
    text = result.blocks[0].text
    assert "WEBVTT" not in text and "color" not in text and "align" not in text
    assert "invented" not in text and "intro" not in text


def test_speakers_start_their_own_lines_and_name_the_part(tmp_path):
    result = captions.parse_captions(write(tmp_path, "t.vtt", VTT))
    assert result.blocks[0].text == (
        "Ada Gardener: Compost is dark and crumbly. It smells like a forest floor.\n"
        "Ben Rootes: Then the worms have done their work."
    )
    assert result.blocks[0].printed_label == "0:01-0:09, Ada Gardener, Ben Rootes"
    assert result.report["speakers"] == ["Ada Gardener", "Ben Rootes"]


def test_rolling_automatic_captions_keep_each_line_once(tmp_path):
    result = captions.parse_captions(write(tmp_path, "auto.vtt", ROLLING))
    assert result.blocks[0].text == (
        "sow seeds at a depth of about twice their width and keep the surface moist"
    )
    assert (result.blocks[0].start_ms, result.blocks[0].end_ms) == (1000, 7000)


def test_long_talks_are_cut_into_parts_of_whole_cues(tmp_path):
    cues = "\n".join(
        f"{i}\n00:{i // 60:02}:{i % 60:02},000 --> 00:{i // 60:02}:{i % 60:02},900\n"
        f"Sentence number {i} about soil and water.\n"
        for i in range(1, 200)
    )
    result = captions.parse_captions(write(tmp_path, "long.srt", cues))
    assert len(result.blocks) > 5
    assert all(len(b.text) <= captions.PART_CHARS + 60 for b in result.blocks)
    joined = " ".join(b.text for b in result.blocks)
    assert all(f"Sentence number {i} about" in joined for i in range(1, 200))
    starts = [b.start_ms for b in result.blocks]
    assert starts == sorted(starts)
    assert all(
        a.end_ms <= b.start_ms for a, b in zip(result.blocks, result.blocks[1:], strict=False)
    )


def test_hours_windows_line_endings_a_bom_and_western_encoding(tmp_path):
    text = "\ufeff1\r\n01:02:03,400 --> 01:02:05,000\r\nCafé gardens bloom.\r\n"
    result = captions.parse_captions(write(tmp_path, "w.srt", text))
    assert result.blocks[0].printed_label == "1:02:03-1:02:05"
    assert result.blocks[0].text == "Café gardens bloom."
    cp = write(tmp_path, "cp.srt", "1\n00:00:01,000 --> 00:00:02,000\nCafé\n", "cp1252")
    assert captions.parse_captions(cp).blocks[0].text == "Café"


@pytest.mark.parametrize(
    ("stamp", "ms"),
    [("00:00:01,000", 1000), ("01:02.5", 62_500), ("1:00:00.001", 3_600_001)],
)
def test_timestamps(stamp, ms):
    assert captions.to_ms(stamp) == ms


@settings(max_examples=150, deadline=None)
@given(st.text(max_size=400))
def test_any_text_is_read_or_refused_never_crashes(tmp_path_factory, text):
    path = tmp_path_factory.mktemp("fuzz") / "x.vtt"
    path.write_text(text, encoding="utf-8")
    try:
        result = captions.parse_captions(path)
    except UnreadableFile:
        return
    assert all(b.end_ms > b.start_ms >= 0 for b in result.blocks)


# ---- finding and citing -----------------------------------------------------------------


def test_results_and_citations_say_when_it_is_spoken(lib, tmp_path):
    receipt = lib.add_file(write(tmp_path, "Garden Talk.srt", SRT))
    hit = searching.search(lib.conn, "feed the soil")[0]
    assert hit.exact and hit.location == "part 1, at 0:01-12:40"
    anchor = anchors.pin(lib.conn, receipt.edition_id, 1, "let roots grow down")
    found = anchors.resolve(lib.conn, anchor)
    assert found.status == "ok" and found.location == "part 1, at 0:01-12:40"
    with pytest.raises(anchors.QuoteError, match="not on part 1"):
        anchors.pin(lib.conn, receipt.edition_id, 1, "words nobody said")


def test_you_can_still_say_what_kind_of_work_it_is(lib, tmp_path):
    lib.add_file(write(tmp_path, "Lecture 3.vtt", VTT), kind="course")
    assert lib.conn.execute("SELECT kind FROM work").fetchone()["kind"] == "course"


# ---- refusing what cannot be read -------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("just some words\nwith no timings\n", "no captions"),
        ("1\n00:00:05,000 --> 00:00:01,000\nbackwards\n", "ends before it starts"),
        ("1\n00:00:01,000 --> soon\nbad\n", "not readable"),
        ("1\n00:99:01,000 --> 00:99:02,000\nbad\n", "not readable"),
        ("WEBVTT\n\n00:01.000 --> 00:02.000\n<b></b>\n", "no captions"),
    ],
)
def test_bad_caption_files_are_refused_with_a_reason(tmp_path, text, reason):
    with pytest.raises(UnreadableFile, match=reason):
        captions.parse_captions(write(tmp_path, "bad.srt", text))


def test_an_oversized_file_is_refused_before_it_is_read(tmp_path, monkeypatch):
    monkeypatch.setattr(captions, "MAX_FILE_BYTES", 10)
    with pytest.raises(UnreadableFile, match="larger"):
        captions.parse_captions(write(tmp_path, "big.srt", SRT))
