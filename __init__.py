"""Subtitle files for Hermes: find where something is said, read what is said at a time, and check them, read-only.

Configure ``plugins.entries.subtitle-search.settings.paths`` with .srt and .vtt files or folders holding them (see
README.md). The plugin registers three fixed tools, offered to the model only while a path is configured. Everything
is read locally with the standard library; nothing is written and nothing goes over the network.
"""
from __future__ import annotations

import json
import logging

from . import library, schemas

logger = logging.getLogger(__name__)

TOOLSET = "subtitle_search"
MAX_ARGUMENT_CHARS = 300
MAX_NAME_CHARS = 1_000  # of a file, with its folders


class _BadArgument(ValueError):
    pass


def _text(args: dict, key: str, longest: int = MAX_ARGUMENT_CHARS) -> str | None:
    value = args.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str) or len(value) > longest:
        raise _BadArgument(f"{key} must be text of at most {longest} characters")
    return value.strip()


def _number(args: dict, key: str, default: int, low: int, high: int) -> int:
    value = args.get(key)
    if value is None:
        return default
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise _BadArgument(f"{key} must be an integer from {low} to {high}")
    return value


def _moment(args: dict, key: str) -> int | None:
    value = _text(args, key)
    try:
        return None if value is None else library.moment(value)
    except ValueError as exc:
        raise _BadArgument(f"{key}: {exc}") from None


def register(ctx):
    def paths():
        return library.configured_paths(ctx.get_config("paths", default=[]))

    def files(args):
        chosen = paths()
        if not chosen:
            raise library.SettingsError("no paths are configured (plugins.entries.subtitle-search.settings.paths)")
        encoding = library.configured_encoding(ctx.get_config("encoding", default=""))
        return library.Library(chosen, encoding, _text(args, "file", MAX_NAME_CHARS))

    def search(args):
        query, speaker = _text(args, "query"), _text(args, "speaker")
        if query is None:
            raise _BadArgument("query is required: the words to find")
        context, limit = _number(args, "context", 1, 0, 10), _number(args, "limit", 20, 1, 100)
        offset = _number(args, "offset", 0, 0, 10_000_000)
        return library.search(files(args), query, speaker, context, limit, offset)

    def read(args):
        if _text(args, "file", MAX_NAME_CHARS) is None:
            raise _BadArgument("file is required: the name subtitles_search gives, or a part of it that only one file has")
        start, end = _moment(args, "from") or 0, _moment(args, "to")
        if end is not None and end <= start:
            raise _BadArgument("to must be after from")
        limit, offset = _number(args, "limit", 200, 1, 1000), _number(args, "offset", 0, 0, 10_000_000)
        return library.read(files(args), start, end, limit, offset)

    def check(args):
        style, kind = args.get("style"), args.get("kind") or None
        if style is not None and not isinstance(style, bool):
            raise _BadArgument("style must be true or false")
        every = library.TIMING + library.STYLE
        if kind is not None and kind not in every:
            raise _BadArgument("kind must be one of: " + ", ".join(every))
        limit, offset = _number(args, "limit", 20, 1, 200), _number(args, "offset", 0, 0, 10_000_000)
        return library.check(files(args), (kind,) if kind else every if style else library.TIMING, limit, offset)

    def handler(name, work):
        def handle(args: dict, **kwargs) -> str:
            try:
                result = work(args or {})
            except (_BadArgument, library.SettingsError, library.LookupFailed) as exc:
                result = {"error": str(exc)}
            except Exception as exc:
                logger.warning("%s failed: %s", name, exc)
                result = {"error": f"{name} failed: {exc}"}
            return json.dumps(result, ensure_ascii=False)
        return handle

    def available() -> bool:
        try:
            return bool(paths())
        except library.SettingsError:
            return False

    for name, schema, work, description in (
        ("subtitles_search", schemas.SUBTITLES_SEARCH, search, "Find where something is said in subtitle files"),
        ("subtitles_read", schemas.SUBTITLES_READ, read, "Read a subtitle file by time"),
        ("subtitles_check", schemas.SUBTITLES_CHECK, check, "Find mistakes in subtitle files"),
    ):
        ctx.register_tool(name=name, toolset=TOOLSET, schema=schema, handler=handler(name, work),
                          check_fn=available, description=description)
