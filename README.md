# hermes-subtitle-search

A [Hermes Agent](https://github.com/NousResearch/hermes-agent) plugin for **subtitle files** (SubRip `.srt` and WebVTT
`.vtt`): of films and series, lectures, meeting recordings, or captions downloaded with a video. The agent can find
where something is said, read what is said between two times, and find mistakes in the files.

Everything is read on your machine, read-only, with Python's standard library. No model and no video is
downloaded. This plugin is not affiliated with any of the programs or services named here.

## Tools

| Tool | What it does |
|---|---|
| `subtitles_search` | Where words are said: file, start and end time, the text, and the subtitles before and after (`context`). The words must follow each other. Case, accents, punctuation and line breaks do not matter, and a phrase may run on into the next subtitle. With `speaker`, only what that speaker says, for WebVTT files that name speakers. |
| `subtitles_read` | What is said in one file, from one time to another or from start to end. |
| `subtitles_check` | Mistakes in the files, see below. |

`file` is a file as the results name it, or any text in its name or folder: a title, or `.en` for a language. All
tools are paged with `limit` and `offset`.

Questions they answer: "In which episode do they say 'winter is coming'?", "What did Ann say about the budget?",
"Summarise the lecture from 20:00 to 35:00", "What is said at 1:12:30?", "Do these subtitles have mistakes?"

They are offered to the model only while at least one path is configured.

## Install

```bash
hermes plugins install subtitle-search --enable
```

Hermes Agent 1.1.0 or later is needed.

## Configure

```yaml
plugins:
  entries:
    subtitle-search:
      settings:
        paths:                      # folders to look in, or single files
          - ~/Videos
          - ~/Downloads/lecture.vtt
        encoding: windows-1254      # optional: for older files that are not UTF-8
```

A file named in `paths` is read whatever its name, and a folder named there is looked through whatever its name, also
when they are hidden or symbolic links. In these folders and their subfolders, the files read are those ending in `.srt`
and `.vtt`; the hidden folders, hidden files and symbolic links in them are skipped. A file reached by two paths is read
once. Anything that is not a regular file, such as a named pipe, is reported and not read. Files are named by their path
inside the configured folder (`Series/S01E02.en.srt`).

## How it reads subtitles

- SubRip has no standard, so it is read as it is found: numbers or blank lines that are missing, blank lines inside a
  text, times such as `1:02,5` or `00:00:01.250`, and arrows written as `->`.
- WebVTT is read by the [W3C rules](https://www.w3.org/TR/webvtt1/): a cue whose timing is not valid is left out, as
  browsers do, and `subtitles_check` reports it. Comments and styles are not text.
- Tags such as `<i>`, `<font>`, `<v Ann>` and `{\an8}` are taken out. A speaker named by `<v>` is shown before the text.
- A line break inside a subtitle is shown as ` / `, and the break between two subtitles of a match as ` | `.
- Captions that roll up, such as YouTube's automatic ones, repeat each line in the next cue. The repeats are left out,
  so a phrase is found once.
- Words match from their start: `run` finds `running`, not `overrun`. In Chinese, Japanese, Thai and other scripts
  without spaces, a match can start anywhere.
- Files are read as UTF-8 or UTF-16, else in the `encoding` you set, or as Windows-1252. The result says how many files
  are concerned.

## What it checks

- Timing: `unreadable` timings, an `arrow` written as `->`, subtitles that end before they start
  (`ends_before_start`), `overlap`, are `out_of_order`, or are `empty`.
- Style, listed with `style: true` and always counted: more than 20 characters a second (`too_fast`), shown for less
  than 5/6 of a second (`too_short`) or more than 7 seconds (`too_long`), a line of more than 42 characters
  (`long_line`), more than two lines (`many_lines`). A Chinese, Japanese or Korean character counts as two. These are
  usual limits for adults; a finding is not always a mistake. They are not checked in captions that roll up.

## Limits

Each call reads at most 10,000 files, 32 MB per file and 256 MB in all, for at most 60 seconds, and answers with at most
about 120,000 characters; anything left out is reported. A file keeps at most 200,000 subtitles and a subtitle 20,000
characters. Nothing is kept between calls. Other formats, such as ASS, SUB and TTML, and subtitles inside video files are
not read.

## Tests

The plugin is written with Hermes's plugin SDK, `hermes_sdk`, which comes with Hermes Agent 1.1.0 and later and is not on
PyPI. Point `PYTHONPATH` at a Hermes Agent checkout, in a Python that has `pytest` and `pydantic`:

```bash
PYTHONPATH=/path/to/hermes-agent python -m pytest -c tests/pytest.ini tests
```

Set `SUBTITLE_SEARCH_REAL` to `.srt` files or folders to also read real files and compare the times and texts with the
[`srt`](https://pypi.org/project/srt/) package. On the subtitles of the open films Sintel and Tears of Steel in 20
languages and the test files of `srt` and `webvtt-py`, all 1,936 subtitles of 39 files agree. `srt` refuses 7 more:
four that are wrong on purpose, two with `->` arrows and one with a byte-order mark after its first line. The WebVTT reader finds the number of
cues, and the times, that W3C's web-platform-tests expect in all 40 test files that state them.

## License

MIT
