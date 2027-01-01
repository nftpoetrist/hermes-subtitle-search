"""Subtitle files for Hermes: find where something is said, read what is said at a time, and check them, read-only.

Configure ``plugins.entries.subtitle-search.settings.paths`` with .srt and .vtt files or folders holding them (see
README.md). The plugin declares three fixed tools, offered to the model only while a path is configured. Everything
is read locally with the standard library; nothing is written and nothing goes over the network.
"""
from __future__ import annotations

import functools
import logging

from hermes_sdk import Plugin, Services, ToolCall, ToolError

from . import library, schemas

logger = logging.getLogger(__name__)
plugin = Plugin()

TOOLSET = "subtitle_search"


class _BadArgument(ValueError):
    pass


def _paths(services: Services):
    return library.configured_paths(services.settings.get("paths", []))


def _configured(services: Services) -> bool:
    try:
        return bool(_paths(services))
    except library.SettingsError:
        return False


def _files(services: Services, file: str | None) -> library.Library:
    chosen = _paths(services)
    if not chosen:
        raise library.SettingsError("no paths are configured (plugins.entries.subtitle-search.settings.paths)")
    return library.Library(chosen, library.configured_encoding(services.settings.get("encoding", "")), file)


def _moment(name: str, value: str | None) -> int | None:
    try:
        return None if value is None else library.moment(value)
    except ValueError as exc:
        raise _BadArgument(f"{name}: {exc}") from None


def _tool(summary: str):
    """Declare a tool that answers with what went wrong instead of raising it."""
    def declare(work):
        @functools.wraps(work)
        def answer(ctx, args):
            try:
                return work(ctx, args)
            except (_BadArgument, library.SettingsError, library.LookupFailed) as exc:
                return ToolError(str(exc))
            except Exception as exc:
                logger.warning("%s failed: %s", work.__name__, exc)
                return ToolError(f"{work.__name__} failed: {exc}")
        return plugin.tool(answer, available=_configured, toolset=TOOLSET, summary=summary)
    return declare


@_tool("Find where something is said in subtitle files")
def subtitles_search(ctx: ToolCall, args: schemas.Search) -> dict:
    """Find where words are said in the user's subtitle files (.srt and .vtt of films, series, lectures, meetings or
    downloaded captions), with the file, the time and the lines before and after. The words must follow each other;
    case, accents, punctuation and line breaks do not matter, and a phrase may run on into the next subtitle. Read-only.
    """
    return library.search(_files(ctx.services, args.file), args.query, args.speaker, args.context, args.limit, args.offset)


@_tool("Read a subtitle file by time")
def subtitles_read(ctx: ToolCall, args: schemas.Read) -> dict:
    """What is said in one of the user's subtitle files, from one time to another or from start to end, for example
    to summarise a scene or a lecture. Lines that captions repeat while they roll up are left out.
    """
    start, end = _moment("from", args.start) or 0, _moment("to", args.end)
    if end is not None and end <= start:
        raise _BadArgument("to must be after from")
    return library.read(_files(ctx.services, args.file), start, end, args.limit, args.offset)


@_tool("Find mistakes in subtitle files")
def subtitles_check(ctx: ToolCall, args: schemas.Check) -> dict:
    """Find mistakes in the user's subtitle files: timings that players cannot read, subtitles that end before they
    start, overlap, are out of order or empty. With style, also those that are too fast to read, shown too briefly or
    too long, or have long or many lines. Style mistakes are always counted.
    """
    kinds = (args.kind,) if args.kind else library.TIMING + library.STYLE if args.style else library.TIMING
    return library.check(_files(ctx.services, args.file), kinds, args.limit, args.offset)
