# 17. Talks and videos: transcripts

## The idea

Much of what you learn comes from talks, lectures and course videos, not books. The
library cannot listen to a video, but almost every video has **captions**: a text file
of what is said and when. Import the captions and the talk becomes searchable and
citable like a book, with one difference: a location is a **time**, so a result tells
you where to press play.

```
part 7, at 12:34-13:40, Ada Gardener
```

## What a caption file looks like

SubRip (`.srt`), the oldest common format:

```
2
00:00:04,500 --> 00:00:08,250
<i>Healthy soil</i> grows healthy plants,
so feed the soil and not the plant.
```

WebVTT (`.vtt`), the web's format, adds a header, comments (`NOTE`), styles, cue
settings after the times (`align:start`), and speaker tags (`<v Ada Gardener>`).

Each block is a **cue**: a number or name, a start and end time, and a line or two of
speech. `parsers/captions.py` reads both formats with the standard library.

## From cues to parts

A cue is a few seconds of speech, too short to be a useful result. So cues are grouped,
whole and in order, into **parts** of about a minute (900 characters). Each part keeps its
first start time and last end time in the block's `start_ms` and `end_ms` columns, which
the data model has had since Phase 1 for exactly this. The part's label is its time range
and who speaks in it.

## Cleaning up

* Markup (`<i>`, `<c.green>`, karaoke timestamps) and entities (`&amp;`) become plain
  text, so a quote you copy is what was said.
* A speaker tag puts `Name:` at the start of a line when the speaker changes.
* **Rolling captions.** Automatic captions repeat each line in the next cue while the
  text scrolls: "sow seeds at a depth of", then the same again with "about twice their
  width" under it. Kept as they are, every sentence would appear two or three times. A
  line identical to the one just before it is dropped.
* A cue that ends before it starts, an unreadable time, or cues out of order by more
  than a minute are refused with the line that has the problem. Guessing a time would
  make every citation after it point to the wrong moment.

## Getting captions

* Course platforms usually offer a transcript or caption download for each lesson.
* For a video you are allowed to save, the free tool `yt-dlp` can fetch only its
  captions: `yt-dlp --write-subs --write-auto-subs --sub-langs en --skip-download URL`.
  Human-written captions (`--write-subs`) are better than automatic ones when both exist.

Then `uv run lib add "Lecture 3.vtt"`. A transcript is recorded as a talk; add
`--kind course` for course lessons.

## Check yourself

1. Why group cues into parts instead of making each cue a block?
2. Automatic captions have no punctuation and some wrong words. What does that mean for
   exact search and for meaning search?
3. Why refuse a file with one backwards timing instead of skipping that cue?

<details><summary>Answers</summary>

1. A cue is a fragment ("and that's why"). A result needs enough words to be understood
   and to match a question; a minute of speech reads like a paragraph.
2. Exact search finds only words the captioner got right, so search for distinctive
   words, not long phrases. Meaning search is less affected by missing punctuation and
   still finds the idea. Quotes pinned from automatic captions should be checked against
   the video before you rely on them.
3. A backwards timing usually means the file is damaged or was edited by hand, and later
   times may be wrong too. A refused file is visible; a quietly wrong time would make
   citations point to the wrong moment.
</details>
