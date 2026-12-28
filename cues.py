"""Reading subtitle files: SubRip (.srt) as players read it, and WebVTT (.vtt) by the W3C parser rules."""
from __future__ import annotations

import codecs
import html
import re
from dataclasses import dataclass, field

MAX_CUES = 200_000  # of one file
MAX_CUE_CHARS = 20_000  # of the text of one cue
MAX_PROBLEMS = 200  # kept for one file

_SRT_TIME = r"(?:(\d{1,4})\s?:\s?)?(\d{1,2})\s?:\s?(\d{1,2})(?:\s?[,.:]\s?(\d{1,3}))?"
_SRT_TIMING = re.compile(rf"\s*{_SRT_TIME}\s*(-{{1,3}}>)\s*{_SRT_TIME}(?!\d)")
_VTT_TIME = r"(?:(\d{1,9}):)?([0-5]\d):([0-5]\d)\.(\d{3})"
_VTT_TIMING = re.compile(rf"[ \t\f]*{_VTT_TIME}[ \t\f]*-->[ \t\f]*{_VTT_TIME}(?!\d)")
_TAG = re.compile(r"<[^<>]*>")
_SRT_TAG = re.compile(r"</?[A-Za-z][^<>]*>|\{\\[^{}]*\}")  # <i>, <font ...>, {\an8}; not "a < b"
_VOICE = re.compile(r"<v(?:\.[^\s<>]*)?[ \t\f]+([^<>]+)>")
_CHARSET = re.compile(r"ascii|utf-8|(?:iso|cp|koi8|mac|big5|gb|euc|shift|johab|hp|hz|kz|ptcp|tis)[a-z0-9_-]*")


@dataclass
class Cue:
    number: int  # its place in the file, from 1
    line: int  # of its timing
    start: int  # milliseconds
    end: int
    lines: list[str] = field(default_factory=list)  # without tags
    speakers: list[str] = field(default_factory=list)
    fresh: int = 0  # the lines before this one repeat the cue before, as captions that roll up do


@dataclass
class Subtitles:
    kind: str  # srt or vtt
    cues: list[Cue] = field(default_factory=list)
    problems: list[tuple[int, str, str]] = field(default_factory=list)  # line, kind and message
    rolling: bool = False  # captions that roll up: each cue repeats the end of the one before

    def problem(self, line: int, message: str, kind: str = "unreadable") -> None:
        if len(self.problems) < MAX_PROBLEMS:
            self.problems.append((line, kind, message))


def charset(name: str) -> str | None:
    """The Python codec for a character set, or None. Python's other codecs, such as zlib, are not character sets."""
    try:
        found = codecs.lookup(name.strip()).name
    except (LookupError, ValueError):
        return None
    return found if _CHARSET.fullmatch(found) else None


def decode(data: bytes, fallback: str) -> tuple[str, str]:
    """The text of a file and the encoding it was read in: UTF-8 or UTF-16 if it is that, else *fallback*."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace"), "utf-16"
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode(fallback, "replace"), fallback


def is_webvtt(content: str) -> bool:
    return re.match(r"WEBVTT(?:[ \t\r\n]|\Z)", content) is not None


def read(content: str) -> Subtitles:
    lines = content.replace("\r\n", "\n").replace("\r", "\n").replace("\0", "\ufffd").split("\n")
    # Joined SubRip files have byte-order marks in the middle.
    found = _read_vtt(lines) if is_webvtt(content) else _read_srt([line.replace("\ufeff", "") for line in lines])
    _find_repeats(found)
    return found


def _milliseconds(hours: str | None, minutes: str, seconds: str, fraction: str | None) -> int:
    whole = int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)
    return whole * 1000 + int((fraction or "0").ljust(3, "0"))


def _add(out: Subtitles, line: int, match: re.Match, text: list[str]) -> bool:
    """Add a cue; False when the file has too many."""
    if len(out.cues) >= MAX_CUES:
        out.problem(line, f"only the first {MAX_CUES} cues are read")
        return False
    times = [part for part in match.groups() if part is None or not part.endswith(">")]
    joined = "\n".join(text)[:MAX_CUE_CHARS]
    speakers = []
    if out.kind == "vtt":
        speakers = list(dict.fromkeys(" ".join(html.unescape(name).split()) for name in _VOICE.findall(joined)))
        joined = html.unescape(_TAG.sub("", joined))
    else:
        joined = _SRT_TAG.sub("", joined)
    shown = [" ".join(part.split()) for part in joined.split("\n")]
    out.cues.append(Cue(len(out.cues) + 1, line, _milliseconds(*times[:4]), _milliseconds(*times[4:]),
                        [part for part in shown if part], speakers))
    return True


def _read_srt(lines: list[str]) -> Subtitles:
    """A cue is a timing line and what follows it, up to the number and timing of the next. Blank lines inside a
    text, missing numbers and missing blank lines between cues are common, so none of them ends a cue by itself. Some
    files write the arrow as ->, which players do not take for a timing."""
    out = Subtitles("srt")
    timing: tuple[int, re.Match] | None = None
    text: list[str] = []
    short_arrows: list[int] = []
    for number, line in enumerate(lines, 1):
        match = _SRT_TIMING.match(line) if "->" in line else None
        if match is None and "-->" not in line:
            if timing or line.strip():
                text.append(line)
            continue
        if match is None:
            out.problem(number, f"the timing cannot be read: {line.strip()[:80]}")
        elif match[5] != "-->":
            short_arrows.append(number)
        _drop_number(text)
        if timing:
            if not _add(out, *timing, text):
                break
        elif text:
            out.problem(max(1, number - len(text) - 1), "text before the first timing, or after one that cannot be read")
        timing, text = (number, match) if match else None, []
    else:
        if timing:
            _add(out, *timing, text)
        elif text:
            out.problem(len(lines), "text without a timing")
    if short_arrows:
        out.problem(short_arrows[0], f"{len(short_arrows)} timings, this one first, have -> for -->: players may skip them", "arrow")
    return out


def _drop_number(text: list[str]) -> None:
    """Take the number of the next cue off the end of a text: digits alone on the line before the timing, or alone
    between blank lines."""
    last = len(text)
    while last and not text[last - 1].strip():
        last -= 1
    if last and text[last - 1].strip().isdecimal() and (last == len(text) or not text[last - 2].strip()):
        del text[last - 1:]


def _read_vtt(lines: list[str]) -> Subtitles:
    """By the W3C algorithm, without what only styling needs: a line with --> starts a cue, whose text runs to the next
    blank line or line with -->. All other lines are the header, identifiers, comments and styles. A cue whose timing is
    not valid is left out, as browsers do."""
    out = Subtitles("vtt")
    index = 1
    while index < len(lines):
        index += 1
        if "-->" not in lines[index - 1]:
            continue
        number = first = index  # the timing's line number, and the index of the line after it
        while index < len(lines) and lines[index] and "-->" not in lines[index]:
            index += 1
        match = _VTT_TIMING.match(lines[number - 1])
        if match is None:
            out.problem(number, f"the timing is not valid, so browsers leave the cue out: {lines[number - 1].strip()[:80]}")
        elif not _add(out, number, match, lines[first:index]):
            break
    return out


def _find_repeats(found: Subtitles) -> None:
    """Captions made for rolling up, such as YouTube's automatic ones, repeat the last line of a cue at the start of the
    next. When a file does that, each cue notes where its own text starts, so that a search finds it once."""
    repeats = []
    for before, cue in zip(found.cues, found.cues[1:]):
        same = 0
        if cue.start - before.end <= 100:
            for count in range(min(len(cue.lines), len(before.lines), 4), 0, -1):
                if cue.lines[:count] == before.lines[-count:]:
                    same = count
                    break
        repeats.append(same)
    found.rolling = len(repeats) >= 4 and sum(map(bool, repeats)) * 3 >= len(repeats)
    if found.rolling:
        for cue, same in zip(found.cues[1:], repeats):
            cue.fresh = same
