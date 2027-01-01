"""What the tools answer: where something is said, what is said at a time, and subtitles with mistakes."""
from __future__ import annotations

import json
import os
import re
import stat
import time as clock
import unicodedata
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from . import cues
from .cues import Cue, Subtitles

SUFFIXES = (".srt", ".vtt")
MAX_FILES = 10_000
WALK_BUDGET = 50_000
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_CALL_BYTES = 256 * 1024 * 1024  # of all files one call reads
MAX_SECONDS = 60  # for reading the files in one call
MAX_LISTED = 50_000  # findings kept for paging in one call
MAX_RESULT = 120_000  # characters of one answer

TIMING = ("unreadable", "arrow", "ends_before_start", "out_of_order", "overlap", "empty")
STYLE = ("too_fast", "too_short", "too_long", "long_line", "many_lines")
# Limits that are usual in subtitle guidelines, for adults and languages written with letters.
FASTEST = 20  # characters a second
SHORTEST, LONGEST = 833, 7_000  # milliseconds
LINE_LENGTH, LINES = 42, 2


class SettingsError(ValueError):
    """The plugin settings are unusable."""


class LookupFailed(ValueError):
    """A file asked for does not exist."""


def configured_paths(value: Any) -> list[Path]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(p, str) and p.strip() for p in value):
        raise SettingsError("settings.paths must be a list of folders or .srt / .vtt files")
    return [Path(p.strip()).expanduser() for p in value]


def configured_encoding(value: Any) -> str:
    if value in (None, ""):
        return "cp1252"
    codec = cues.charset(value) if isinstance(value, str) else None
    if codec is None:
        raise SettingsError("settings.encoding must name a character set, such as windows-1254, gb18030 or iso-8859-2")
    return codec


def discover(paths: list[Path], problems: list[str]) -> dict[str, Path]:
    """The subtitle files under *paths* by the name the tools use: the path inside the configured folder."""
    found: dict[str, Path] = {}
    seen: set[str] = set()
    for root in paths:
        if root.is_file():
            files: Iterator[tuple[str, Path]] = iter([(root.name, root)])
        elif root.is_dir():
            files = _walk(root, problems)
        else:
            problems.append(f"{root}: no such file or folder")
            continue
        for name, path in files:
            real = os.path.realpath(path)
            if real in seen:
                continue
            seen.add(real)
            if len(found) >= MAX_FILES:
                problems.append(f"only the first {MAX_FILES} files are used; configure narrower paths")
                return found
            if name in found:  # the same path inside two configured folders
                name = f"{root.name}/{name}"
            base, number = name, 2
            while name in found:
                name, number = f"{base} ({number})", number + 1
            found[name] = path
    return found


def _walk(root: Path, problems: list[str]) -> Iterator[tuple[str, Path]]:
    looked = 0
    for folder, names, files in os.walk(root, onerror=lambda exc: problems.append(str(exc))):
        looked += 1
        if looked > WALK_BUDGET:
            problems.append(f"{root}: stopped looking after {WALK_BUDGET} folders")
            return
        names[:] = sorted(n for n in names if not n.startswith("."))
        for name in sorted(files):
            path = Path(folder, name)
            if name.lower().endswith(SUFFIXES) and not name.startswith(".") and not path.is_symlink():
                yield path.relative_to(root).as_posix(), path


_APOSTROPHES = re.compile(r"['\u2018\u2019\u02bc\u00b4`]")
_NOT_WORDS = re.compile(r"[\W_]+")
_VOICED = "\u3099\u309a"  # the marks that make ka into ga in Japanese are part of the letter


def fold(text: str) -> str:
    """For comparing: case, accents, punctuation and line breaks ignored; "Don't!" is dont."""
    text = _APOSTROPHES.sub("", text.casefold())
    if not text.isascii():
        text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c) or c in _VOICED)
        text = unicodedata.normalize("NFC", text)
    return _NOT_WORDS.sub(" ", text).strip()


# Scripts written without spaces: a word can start anywhere in them.
_NO_SPACES = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def stamp(milliseconds: int) -> str:
    seconds, rest = divmod(milliseconds, 1000)
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}.{rest:03}"


def moment(value: str) -> int:
    """Milliseconds of 1:02:03, 12:30, 00:12:30,500 or 90 (seconds)."""
    found = re.fullmatch(r"(?:(?:(\d{1,4}):)?(\d{1,4}):)?(\d{1,6})(?:[.,](\d{1,3}))?", value.strip())
    if not found:
        raise ValueError("write a time as 1:02:03, 12:30 or 00:12:30.500")
    hours, minutes, seconds, fraction = found.groups()
    return ((int(hours or 0) * 60 + int(minutes or 0)) * 60 + int(seconds)) * 1000 + int((fraction or "0").ljust(3, "0"))


class Library:
    """The configured files for one call."""

    def __init__(self, paths: list[Path], encoding: str, file: str | None):
        self.problems: list[str] = []
        self.encoding = encoding
        self.files = discover(paths, self.problems)
        self.files_read = self.cues_read = self.undeclared = 0
        if file is not None:
            chosen = {file: self.files[file]} if file in self.files else {
                name: path for name, path in self.files.items() if file.casefold() in name.casefold()}
            if not chosen:
                raise LookupFailed(f"no configured file has {file!r} in its name")
            self.files = chosen

    def subtitles(self) -> Iterator[tuple[str, Subtitles]]:
        left = MAX_CALL_BYTES
        end = clock.monotonic() + MAX_SECONDS
        for file, path in self.files.items():
            if clock.monotonic() > end:
                self.problems.append(f"{file} and the files after it were not read: more than {MAX_SECONDS} s; pass file")
                return
            try:
                info = path.stat()
                if not stat.S_ISREG(info.st_mode):  # opening a named pipe would wait for a writer, maybe for ever
                    self.problems.append(f"{file}: not a regular file, not read")
                    continue
                size = info.st_size
                if size > MAX_FILE_BYTES:
                    self.problems.append(f"{file}: larger than {MAX_FILE_BYTES // 2**20} MB, not read")
                    continue
                left -= size
                if left < 0:
                    self.problems.append(f"{file} and the files after it were not read: more than "
                                         f"{MAX_CALL_BYTES // 2**20} MB in all; pass file")
                    return
                with open(path, "rb") as handle:
                    data = handle.read(MAX_FILE_BYTES + 1)
            except OSError as exc:
                self.problems.append(f"{file}: {exc.strerror or exc}")
                continue
            content, encoding = cues.decode(data, self.encoding)
            self.undeclared += not encoding.startswith("utf")
            found = cues.read(content)
            self.files_read += 1
            self.cues_read += len(found.cues)
            if not found.cues:
                self.problems.append(f"{file}: no cues in it")
            elif found.kind == "srt" and path.suffix.lower() == ".vtt":
                self.problems.append(f"{file}: does not start with WEBVTT, so browsers do not load it; read as SubRip")
            yield file, found

    def finish(self, out: dict[str, Any]) -> dict[str, Any]:
        out = {"files_read": self.files_read, "cues_read": self.cues_read, **out}
        if self.undeclared:
            self.problems.append(f"{self.undeclared} files are not UTF-8; they were read as {self.encoding} "
                                 "(settings.encoding changes this)")
        if self.problems:
            out["problems"] = self.problems[:50]
        for most in (100, 50, 20, 10, 5, 2):
            if len(json.dumps(out, ensure_ascii=False)) <= MAX_RESULT:
                break
            out = _shorten(out, most)
            out["shortened"] = f"too long: only the first {most} entries of each list, and long texts are cut"
        return out


def _shorten(value: Any, most: int) -> Any:
    if isinstance(value, dict):
        return {key: _shorten(item, most) for key, item in list(value.items())[:most]}
    if isinstance(value, list):
        return [_shorten(item, most) for item in value[:most]]
    return value[:most * 20] + "…" if isinstance(value, str) and len(value) > most * 20 else value


def _said(cue: Cue, fresh: bool) -> str:
    """The text of a cue in one line, with the speaker WebVTT names; *fresh* leaves out what it repeats."""
    text = " / ".join(cue.lines[cue.fresh:] if fresh else cue.lines)
    return f"{', '.join(cue.speakers)}: {text}" if cue.speakers else text


# --- Where something is said -----------------------------------------------------------------------------

def search(library: Library, phrase: str, speaker: str | None, context: int, limit: int, offset: int) -> dict[str, Any]:
    """Each place where *phrase* is said, also when it runs on into the next cue."""
    wanted = fold(phrase)
    if not wanted:
        raise LookupFailed("query needs letters or digits to look for")
    start_of_word = not _NO_SPACES.match(wanted)
    needle = f" {wanted}" if start_of_word else wanted
    voice = fold(speaker) if speaker else ""
    rows: list[dict[str, Any]] = []
    total, by_file = 0, Counter()
    for file, found in library.subtitles():
        said = [(cue, text) for cue in found.cues if (text := fold(" ".join(cue.lines[cue.fresh:])))]
        spoken, texts = [cue for cue, _ in said], [text for _, text in said]
        starts, length = [], 0  # where each cue's text starts in the whole
        for text in texts:
            length += 1
            starts.append(length)
            length += len(text)
        whole = f" {' '.join(texts)} "
        at = whole.find(needle)
        while at >= 0:
            first = bisect_right(starts, at + start_of_word) - 1
            last = bisect_right(starts, at + len(needle) - 1) - 1
            hit = spoken[first:last + 1]
            if not voice or any(voice in fold(name) for cue in hit for name in cue.speakers):
                total += 1
                by_file[file] += 1
                if offset < total <= offset + limit:
                    row = {"file": file, "at": stamp(hit[0].start), "to": stamp(hit[-1].end), "cue": hit[0].number,
                           "text": " | ".join(_said(cue, True) for cue in hit)}
                    if context:
                        row["before"] = [_said(cue, True) for cue in spoken[max(0, first - context):first]]
                        row["after"] = [_said(cue, True) for cue in spoken[last + 1:last + 1 + context]]
                    rows.append(row)
            at = whole.find(needle, at + len(needle))
    out: dict[str, Any] = {"total": total, "matches": rows}
    if len(by_file) > 1:
        out["by_file"] = dict(by_file.most_common(50))
    if total > offset + limit:
        out["next_offset"] = offset + limit
    return library.finish(out)


# --- What is said at a time ------------------------------------------------------------------------------

def read(library: Library, start: int, end: int | None, limit: int, offset: int) -> dict[str, Any]:
    if len(library.files) > 1:
        raise LookupFailed("several files match; pass the name of one: " + ", ".join(list(library.files)[:20]))
    file, found = next(library.subtitles(), ("", None))
    if found is None:
        raise LookupFailed("; ".join(library.problems) or "no file could be read")
    chosen = [cue for cue in found.cues if cue.lines[cue.fresh:] and cue.end > start and (end is None or cue.start < end)]
    out: dict[str, Any] = {"file": file, "ends_at": stamp(max((cue.end for cue in found.cues), default=0)), "total": len(chosen),
                           "cues": [f"{stamp(cue.start)} {_said(cue, True)}" for cue in chosen[offset:offset + limit]]}
    if found.rolling:
        out["note"] = "the captions roll up; the lines each cue repeats are left out"
    if len(chosen) > offset + limit:
        out["next_offset"] = offset + limit
    return library.finish(out)


# --- Mistakes --------------------------------------------------------------------------------------------

def _width(text: str) -> int:
    """Characters as they are read: a Chinese, Japanese or Korean one counts as two."""
    return len(text) if text.isascii() else sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def mistakes(found: Subtitles) -> Iterator[tuple[str, int, Cue | None, str]]:
    """(kind, line, cue, message) of what a player or viewer would have trouble with."""
    for line, kind, message in found.problems:
        yield kind, line, None, message
    latest: Cue | None = None  # the cue so far that ends last
    before: Cue | None = None
    for cue in found.cues:
        length = cue.end - cue.start
        if length <= 0:
            yield "ends_before_start", cue.line, cue, f"ends at {stamp(cue.end)}, not after its start"
        if before is not None and cue.start < before.start:
            yield "out_of_order", cue.line, cue, f"starts before cue {before.number}, which comes first in the file"
        elif latest is not None and cue.start < latest.end and length > 0:
            yield "overlap", cue.line, cue, f"starts {(latest.end - cue.start) / 1000:.3f} s before cue {latest.number} ends"
        if not cue.lines:
            yield "empty", cue.line, cue, "has no text"
        before = cue
        if latest is None or cue.end > latest.end:
            latest = cue
        if found.rolling or length <= 0 or not cue.lines:
            continue
        width = sum(_width(text) for text in cue.lines)
        if width * 1000 > FASTEST * length:
            yield "too_fast", cue.line, cue, f"{width * 1000 / length:.1f} characters a second; {FASTEST} is a usual limit"
        if length < SHORTEST:
            yield "too_short", cue.line, cue, f"shown for {length / 1000:.3f} s"
        if length > LONGEST:
            yield "too_long", cue.line, cue, f"shown for {length / 1000:.1f} s"
        if (longest := max(_width(text) for text in cue.lines)) > LINE_LENGTH:
            yield "long_line", cue.line, cue, f"a line of {longest} characters; {LINE_LENGTH} is a usual limit"
        if len(cue.lines) > LINES:
            yield "many_lines", cue.line, cue, f"{len(cue.lines)} lines"


def check(library: Library, kinds: tuple[str, ...], limit: int, offset: int) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    files, total, rolling = [], 0, 0
    for file, found in library.subtitles():
        own: Counter[str] = Counter()
        rolling += found.rolling
        for kind, line, cue, message in mistakes(found):
            own[kind] += 1
            if kind in kinds:
                total += 1
                if total <= MAX_LISTED and offset < total <= offset + limit:
                    row: dict[str, Any] = {"file": file, "line": line, "kind": kind}
                    if cue:
                        row |= {"cue": cue.number, "at": stamp(cue.start), "text": _said(cue, False)[:300]}
                    rows.append({**row, "message": message})
        counts.update(own)
        if own:
            files.append({"file": file, "cues": len(found.cues), **own})
    files.sort(key=lambda row: -sum(count for kind, count in row.items() if kind in kinds))
    out: dict[str, Any] = {"counts": dict(counts.most_common()), "files_with_findings": len(files), "files": files[:20],
                           "total": total, "findings": rows}
    if rolling:
        out["note"] = f"{rolling} files have captions that roll up; reading speed and line length are not checked in them"
    if total > offset + limit:
        out["next_offset"] = offset + limit
    return library.finish(out)
