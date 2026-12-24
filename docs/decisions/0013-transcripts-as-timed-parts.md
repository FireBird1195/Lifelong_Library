# 0013. Transcripts as timed parts

## Context

Talks, lectures and course videos are a large share of what the owner learns from.
Their text comes as caption files (SRT, WebVTT). Decision 0011 noted that subtitles
would get `kind = 'cue'` blocks; the data model has carried `start_ms` and `end_ms` on
blocks since Phase 1.

## Options

1. **One block per cue.** Exact to the second, but a cue is a few words: results would be
   fragments, and meaning search works poorly on very short texts.
2. **One block per transcript.** Searchable, but a result could not say where to play.
3. **Parts: whole cues grouped to about a minute of speech**, each with its start and end
   time. Chosen.
4. Transcribe audio ourselves (Whisper). Useful later for videos without captions; it is
   a model run, not a parser, and belongs with the GPU work.

## Decision

* `parsers/captions.py` reads SRT and WebVTT with the standard library and groups cues
  into parts of up to `PART_CHARS` (900) characters, never splitting a cue.
* Blocks are `kind = 'cue'`, numbered in order; `start_ms` and `end_ms` hold the part's
  time span; `printed_label` holds the range as a player shows it and the speakers.
  Locations read "part 7, at 12:34-13:40, Ada Gardener".
* Rolling repeats from automatic captions are removed (a line identical to the previous
  one is dropped). Markup is removed. Speakers come from WebVTT voice tags.
* Malformed, backwards or badly unordered timings refuse the file with the offending line.
* A transcript is recorded as a `talk` unless the importer says otherwise.

## Consequences

* A citation points to a minute, not a second; the part's time range says where to play.
* Automatic captions carry recognition errors; quotes from them should be checked against
  the video. The garbled-text check does not catch plausible wrong words.

## Revisit if

Results need second-level precision (store each cue's offsets inside the part), or
videos without captions become common (local transcription with Whisper).
