"""What the model can pass to each tool."""

from typing import Annotated, Literal

from hermes_sdk import ToolParams
from pydantic import Field, model_validator

from . import library

MAX_ARGUMENT_CHARS = 300
MAX_NAME_CHARS = 1_000  # of a file, with its folders

_TIME = "a time such as 1:02:03, 12:30 or 00:12:30.500"
_FILE = "Only this file, as the results name it, or every file with this text in its name or folder, such as a title or .en."

File = Annotated[str | None, Field(max_length=MAX_NAME_CHARS, description=_FILE)]
Offset = Annotated[int, Field(ge=0, le=10_000_000, description="Pass next_offset back to read on.")]


def _text(description: str, **more):
    return Field(None, max_length=MAX_ARGUMENT_CHARS, description=description, **more)


def _limit(default: int, most: int):
    return Field(default, ge=1, le=most, description=f"Default {default}.")


class _Params(ToolParams, extra="ignore", str_strip_whitespace=True):
    @model_validator(mode="before")
    @classmethod
    def _leave_out_empty(cls, values):
        """Models send null or "" for an argument they do not use."""
        return {key: value for key, value in values.items()
                if value is not None and not (isinstance(value, str) and not value.strip())}


class Search(_Params):
    query: str = Field(max_length=MAX_ARGUMENT_CHARS, description="Words as they are said, such as: here's looking at you.")
    speaker: str | None = _text("Only when this speaker says it; for WebVTT files that name speakers.")
    file: File = None
    context: int = Field(1, ge=0, le=10, description="Subtitles to show before and after. Default 1.")
    limit: int = _limit(20, 100)
    offset: Offset = 0


class Read(_Params):
    file: str = Field(max_length=MAX_NAME_CHARS, description=_FILE)
    start: str | None = _text(f"Start, {_TIME}. Default: the beginning.", alias="from")
    end: str | None = _text(f"End, {_TIME}. Default: the end.", alias="to")
    limit: int = _limit(200, 1000)
    offset: Offset = 0


class Check(_Params):
    file: File = None
    style: bool = Field(False, description="Also list mistakes of style. Default false.")
    kind: Literal[*library.TIMING, *library.STYLE] | None = Field(None, description="List only this kind.")
    limit: int = _limit(20, 200)
    offset: Offset = 0
