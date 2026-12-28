"""Tool schemas the model reads."""

from . import library

_FILE = {"type": "string",
         "description": "Only this file, as the results name it, or every file with this text in its name or folder, such "
                        "as a title or .en."}
_TIME = "a time such as 1:02:03, 12:30 or 00:12:30.500"


def _page(default: int, most: int) -> dict:
    return {
        "limit": {"type": "integer", "minimum": 1, "maximum": most, "description": f"Default {default}."},
        "offset": {"type": "integer", "minimum": 0, "description": "Pass next_offset back to read on."},
    }


SUBTITLES_SEARCH = {
    "name": "subtitles_search",
    "description": (
        "Find where words are said in the user's subtitle files (.srt and .vtt of films, series, lectures, meetings or "
        "downloaded captions), with the file, the time and the lines before and after. The words must follow each other; "
        "case, accents, punctuation and line breaks do not matter, and a phrase may run on into the next subtitle. Read-only."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Words as they are said, such as: here's looking at you."},
            "speaker": {"type": "string", "description": "Only when this speaker says it; for WebVTT files that name speakers."},
            "file": _FILE,
            "context": {"type": "integer", "minimum": 0, "maximum": 10,
                        "description": "Subtitles to show before and after. Default 1."},
            **_page(20, 100),
        },
        "required": ["query"],
    },
}

SUBTITLES_READ = {
    "name": "subtitles_read",
    "description": (
        "What is said in one of the user's subtitle files, from one time to another or from start to end, for example "
        "to summarise a scene or a lecture. Lines that captions repeat while they roll up are left out."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "file": _FILE,
            "from": {"type": "string", "description": f"Start, {_TIME}. Default: the beginning."},
            "to": {"type": "string", "description": f"End, {_TIME}. Default: the end."},
            **_page(200, 1000),
        },
        "required": ["file"],
    },
}

SUBTITLES_CHECK = {
    "name": "subtitles_check",
    "description": (
        "Find mistakes in the user's subtitle files: timings that players cannot read, subtitles that end before they "
        "start, overlap, are out of order or empty. With style, also those that are too fast to read, shown too "
        "briefly or too long, or have long or many lines. Style mistakes are always counted."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "file": _FILE,
            "style": {"type": "boolean", "description": "Also list mistakes of style. Default false."},
            "kind": {"type": "string", "enum": [*library.TIMING, *library.STYLE], "description": "List only this kind."},
            **_page(20, 200),
        },
    },
}
