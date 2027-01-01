"""Tests on subtitle files written here, in the ways films, players, YouTube and meeting tools write them.

Set ``SUBTITLE_SEARCH_REAL`` to .srt files or folders (separated by the OS path separator) to also read real files and
compare them with the ``srt`` package.
"""
import importlib
import json
import os
import re
import socket
import sys
import threading
import time
from pathlib import Path

import pytest
from hermes_sdk import ToolError
from hermes_sdk.testing import FakeServices, TestHost
from hermes_sdk.tools import ArgumentError

ROOT = Path(__file__).resolve().parents[1]

FILM = """1
00:00:23,000 --> 00:00:24,500
<i>You're a jerk</i>, Thom.

2
00:00:25,000 --> 00:00:27,000
Look Celia, we have to
{\\an8}follow our passions;

3
00:00:27,000 --> 00:00:30,500
... you have your robotics, and I

just want to be awesome in space.

4
00:04:59,000 --> 00:05:01,000
You're a <font color="red">JERK</font>, Thom!
"""
MEETING = """\ufeffWEBVTT - Weekly meeting
Kind: captions

NOTE a comment
it's not said

STYLE
::cue { color: red }

intro
00:01.000 --> 00:03.000 align:start
<v Ann Lee>Hello &amp; welcome,<br> <c.loud>every</c><00:02.000>one</v>

00:03.000 --> 01:00:04.500
<v.first Bob>Thanks. I &lt;3 this.</v> &lt;b&gt;
<v Ann Lee>Don\u2019t mention it!</v>

bad
00:07.00 --> 00:08.000
never shown
00:09.000 --> 00:10.000
The end
"""
ROLLING = """WEBVTT
Kind: captions
Language: en

00:00:00.000 --> 00:00:02.000 align:start position:0%
\x20
hello<00:00:00.500><c> dear</c><00:00:01.000><c> world</c>

00:00:02.000 --> 00:00:02.010 align:start position:0%
hello dear world
\x20

00:00:02.010 --> 00:00:04.000 align:start position:0%
hello dear world
this<00:00:02.500><c> is</c><00:00:03.000><c> fine</c>

00:00:04.000 --> 00:00:04.010 align:start position:0%
this is fine
\x20

00:00:04.010 --> 00:00:06.000 align:start position:0%
this is fine
and<00:00:05.000><c> over</c>
"""


@pytest.fixture(scope="module")
def plugin():
    sys.path.insert(0, str(ROOT.parent))
    try:
        return importlib.import_module(ROOT.name)
    finally:
        sys.path.remove(str(ROOT.parent))


@pytest.fixture(scope="module")
def cues(plugin):
    return sys.modules[f"{ROOT.name}.cues"]


@pytest.fixture(scope="module")
def library(plugin):
    return sys.modules[f"{ROOT.name}.library"]


def _host(plugin, **settings):
    return TestHost(plugin.plugin, services=FakeServices(settings=settings))


def _call(host, name, args):
    """A tool's answer as the model gets it: an error, or a result that survives JSON."""
    try:
        out = host.call_tool(name, args)
    except ArgumentError as refused:
        return {"error": str(refused)}
    return {"error": out.message} if isinstance(out, ToolError) else json.loads(json.dumps(out, allow_nan=False))


def _tools(plugin, *paths, **settings):
    def caller(name):
        def call(**args):
            with _host(plugin, paths=[str(p) for p in paths], **settings) as host:
                return _call(host, name, args)
        return call
    return {tool.name: caller(tool.name) for tool in plugin.plugin.tools}


def _write(path: Path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return path


@pytest.fixture
def folder(tmp_path):
    folder = tmp_path / "videos"
    _write(folder / "Film/Film.en.srt", FILM.replace("\n", "\r\n"))
    _write(folder / "meetings/weekly.vtt", MEETING)
    _write(folder / "talks/Talk.EN.VTT", ROLLING)
    return folder


@pytest.fixture
def tools(plugin, folder):
    return _tools(plugin, folder)


def test_declares_its_tools_and_offers_them_only_while_configured(plugin):
    names, declared = [tool.name for tool in plugin.plugin.tools], (ROOT / "plugin.yaml").read_text(encoding="utf-8")
    assert names == ["subtitles_search", "subtitles_read", "subtitles_check"]
    assert all(f"  - {name}\n" in declared for name in names)
    assert {tool.toolset for tool in plugin.plugin.tools} == {"subtitle_search"}
    with _host(plugin) as host:
        settings = host.services.settings
        assert not any(map(host.is_tool_available, names))
        settings.set("paths", "/somewhere")
        assert all(map(host.is_tool_available, names))
        settings.set("paths", [""])
        assert not any(map(host.is_tool_available, names))
        assert "settings.paths" in _call(host, "subtitles_check", {})["error"]
        settings.set("paths", [])
        assert "no paths" in _call(host, "subtitles_search", {"query": "a"})["error"]


# --- SubRip ----------------------------------------------------------------------------------------------

def _simple(found):
    return [(cue.start, cue.end, cue.lines) for cue in found.cues]


def test_reads_subrip(cues):
    found = cues.read(FILM)
    assert (found.kind, found.problems, found.rolling) == ("srt", [], False)
    assert _simple(found) == [
        (23000, 24500, ["You're a jerk, Thom."]), (25000, 27000, ["Look Celia, we have to", "follow our passions;"]),
        (27000, 30500, ["... you have your robotics, and I", "just want to be awesome in space."]),
        (299000, 301000, ["You're a JERK, Thom!"])]
    assert [(cue.number, cue.line) for cue in found.cues] == [(1, 2), (2, 6), (3, 11), (4, 17)]
    assert _simple(cues.read(FILM.replace("\n", "\r"))) == _simple(found)


@pytest.mark.parametrize("text, expected", [
    ("1\n0:0:1,5 --> 0:0:2\nhi", [(1500, 2000, ["hi"])]), ("00:00:01.250 --> 00:00:02.5 X1:1 X2:2\nhi", [(1250, 2500, ["hi"])]),
    ("01:02 --> 01:03,040\nhi", [(62000, 63040, ["hi"])]), ("1 : 00 : 01 , 000 --> 1:00:02:500\nhi", [(3601000, 3602500, ["hi"])]),
    ("1\n\n00:00:01,000 --> 00:00:02,000\na", [(1000, 2000, ["a"])]),
    ("\n\ufeff1\n00:00:01,000 --> 00:00:02,000\na", [(1000, 2000, ["a"])]),
    ("1\n00:00:01,000 --> 00:00:02,000\na\n2\n00:00:03,000 --> 00:00:04,000\nb", [(1000, 2000, ["a"]), (3000, 4000, ["b"])]),
    ("00:00:01,000 --> 00:00:02,000\na\n\n\n7\n\n00:00:03,000 --> 00:00:04,000\n\nb\n", [(1000, 2000, ["a"]), (3000, 4000, ["b"])]),
    ("00:00:01,000 --> 00:00:02,000\nIn\n1984\n\n00:00:03,000 --> 00:00:04,000\nb", [(1000, 2000, ["In", "1984"]), (3000, 4000, ["b"])]),
    ("00:00:01,000 --> 00:00:02,000\na < b > c, 2 -> 3 {x} <3", [(1000, 2000, ["a < b > c, 2 -> 3 {x} <3"])]),
    ("00:00:01,000 --> 00:00:02,000\n</i><b class='x'>a</b>{\\pos(1,2)}b", [(1000, 2000, ["ab"])]),
    ("00:00:01,000 --> 00:00:02,000\n \n", [(1000, 2000, [])]),
])
def test_subrip_as_it_is_found(cues, text, expected):
    found = cues.read(text)
    assert _simple(found) == expected and found.problems == []


def test_subrip_mistakes(cues):
    found = cues.read("junk\n1\n00:00:01,000 -> 00:00:02,000\na\n2\n00:00:0x,000 --> 00:00:04,000\nlost\n3\n"
                      "00:00:05,000 -> 00:00:06,000\nb\n")
    assert _simple(found) == [(1000, 2000, ["a"]), (5000, 6000, ["b"])]
    assert found.problems == [
        (1, "unreadable", "text before the first timing, or after one that cannot be read"),
        (6, "unreadable", "the timing cannot be read: 00:00:0x,000 --> 00:00:04,000"),
        (7, "unreadable", "text before the first timing, or after one that cannot be read"),
        (3, "arrow", "2 timings, this one first, have -> for -->: players may skip them")]
    assert cues.read("just text").problems == [(1, "unreadable", "text without a timing")]


# --- WebVTT ----------------------------------------------------------------------------------------------

def test_reads_webvtt(cues):
    found = cues.read(cues.decode(MEETING.encode(), "ascii")[0])
    assert found.kind == "vtt" and not found.rolling
    assert [(c.start, c.end, c.lines, c.speakers, c.line) for c in found.cues] == [
        (1000, 3000, ["Hello & welcome, everyone"], ["Ann Lee"], 11),
        (3000, 3604500, ["Thanks. I <3 this. <b>", "Don\u2019t mention it!"], ["Bob", "Ann Lee"], 14),
        (9000, 10000, ["The end"], [], 21)]
    assert found.problems == [(19, "unreadable", "the timing is not valid, so browsers leave the cue out: 00:07.00 --> 00:08.000")]


@pytest.mark.parametrize("text, starts", [
    ("WEBVTT\n\n00:00.000 --> 00:01.000\na", [0]), ("WEBVTT\n00:00.000 --> 00:01.000\na", [0]),
    ("WEBVTT x\nheader\n00:01.000 --> 00:02.000\na", [1000]), ("WEBVTT\n\nid\n00:01.000 --> 00:02.000", [1000]),
    ("WEBVTT\n\nid\nid\n00:01.000 --> 00:02.000", [1000]), ("WEBVTT\n\n-->\n00:04.000 --> 00:05.000\na", [4000]),
    ("WEBVTT\n\n\t00:01.000\t-->00:02.000align:start\na", [1000]), ("WEBVTT\n\n1:00:01.000 --> 100:00:02.000\na", [3601000]),
    ("WEBVTT\n\n00:60.000 --> 01:00.000\na", []), ("WEBVTT\n\n0:01.000 --> 0:02.000\na", []), ("WEBVTT\n\n00:01,000 --> 00:02,000\na", []),
    ("WEBVTT\n\n00:01.000 -> 00:02.000\na", []), ("WEBVTT", []), ("WEBVTT\n\nNOTE x\n\nNOTE\ny", []),
])
def test_webvtt_blocks_and_timings(cues, text, starts):
    assert [cue.start for cue in cues.read(text).cues] == starts


def test_what_is_webvtt(cues):
    assert all(cues.is_webvtt(t) for t in ("WEBVTT", "WEBVTT\n", "WEBVTT x", "WEBVTT\tx", "WEBVTT\r\n"))
    assert not any(cues.is_webvtt(t) for t in ("WEBVTTx", " WEBVTT", "webvtt", ""))


def test_captions_that_roll_up(cues, tools):
    found = cues.read(ROLLING)
    assert found.rolling and [(cue.lines, cue.fresh) for cue in found.cues] == [
        (["hello dear world"], 0), (["hello dear world"], 1), (["hello dear world", "this is fine"], 1),
        (["this is fine"], 1), (["this is fine", "and over"], 1)]
    out = tools["subtitles_search"](query="hello dear world this is fine", file="talk")
    assert out["total"] == 1 and out["matches"][0]["text"] == "hello dear world | this is fine"
    assert tools["subtitles_search"](query="fine", file="talk")["total"] == 1
    read = tools["subtitles_read"](file="talk")
    assert read["cues"] == ["00:00:00.000 hello dear world", "00:00:02.010 this is fine", "00:00:04.010 and over"]
    assert "roll up" in read["note"]
    # Two people saying the same is no rolling, and neither are repeats with a pause between them.
    twice = "".join(f"00:00:{n:02},000 --> 00:00:{n + 1:02},000\nline {n // 4}\n\n" for n in range(0, 16, 2))
    assert not cues.read(twice).rolling and not any(cue.fresh for cue in cues.read(twice).cues)
    one = "".join(f"00:00:{n:02},000 --> 00:00:{n + 1:02},000\nline {max(n, 1)}\n\n" for n in range(8))
    assert not cues.read(one).rolling and not any(cue.fresh for cue in cues.read(one).cues)
    assert not cues.read("00:01 --> 00:02\nNo!\n\n00:02 --> 00:03\nNo!").rolling


def test_character_sets(cues):
    assert cues.decode("é".encode("utf-16"), "ascii") == ("é", "utf-16") and cues.decode(b"\xef\xbb\xbfa", "x") == ("a", "utf-8")
    assert cues.decode("ş".encode("cp1254"), "cp1254") == ("ş", "cp1254")
    assert cues.charset("windows-1254") == "cp1254" and cues.charset("GB18030") == "gb18030"
    assert [cues.charset(name) for name in ("zlib", "punycode", "idna", "undefined", "utf-7", "x", "x\0")] == [None] * 7


# --- subtitles_search ------------------------------------------------------------------------------------

def test_search_shows_where_and_what_is_around(tools):
    out = tools["subtitles_search"](query="you're a JERK thom")
    assert out["total"] == 2 and out["files_read"] == 3 and "by_file" not in out
    assert out["matches"] == [
        {"file": "Film/Film.en.srt", "at": "00:00:23.000", "to": "00:00:24.500", "cue": 1, "text": "You're a jerk, Thom.",
         "before": [], "after": ["Look Celia, we have to / follow our passions;"]},
        {"file": "Film/Film.en.srt", "at": "00:04:59.000", "to": "00:05:01.000", "cue": 4, "text": "You're a JERK, Thom!",
         "before": ["... you have your robotics, and I / just want to be awesome in space."], "after": []}]
    assert "before" not in tools["subtitles_search"](query="jerk", context=0)["matches"][0]
    assert len(tools["subtitles_search"](query="robotics", context=5)["matches"][0]["before"]) == 2


@pytest.mark.parametrize("args, places", [
    ({"query": "Thom, look Celia"}, ["00:00:23.000-00:00:27.000"]), ({"query": "have to follow"}, ["00:00:25.000-00:00:27.000"]),
    ({"query": "passion"}, ["00:00:25.000-00:00:27.000"]), ({"query": "assions"}, []), ({"query": "celia thom"}, []),
    ({"query": "dont mention"}, ["00:00:03.000-01:00:04.500"]), ({"query": "Don't... mention!"}, ["00:00:03.000-01:00:04.500"]),
    ({"query": "welcome", "speaker": "ann"}, ["00:00:01.000-00:00:03.000"]), ({"query": "welcome", "speaker": "bob"}, []),
    ({"query": "jerk", "speaker": "thom"}, []), ({"query": "not said"}, []), ({"query": "never shown"}, []),
    ({"query": "world", "file": "film"}, []), ({"query": "world", "file": ".en."}, ["00:00:00.000-00:00:02.000"]),
])
def test_search(tools, args, places):
    out = tools["subtitles_search"](**args)
    assert [f"{m['at']}-{m['to']}" for m in out["matches"]] == places and out["total"] == len(places)


def test_speakers_are_named(tools):
    match = tools["subtitles_search"](query="mention it")["matches"][0]
    assert match["text"] == "Bob, Ann Lee: Thanks. I <3 this. <b> / Don\u2019t mention it!"
    assert match["before"] == ["Ann Lee: Hello & welcome, everyone"]


def test_search_in_other_scripts(plugin, tmp_path):
    lines = ["他说我爱你", "がっこう", "Ünlü ŞAİR", "ничего себе", "안녕하세요 여러분", "\u266a", "end"]
    text = "".join(f"00:00:{n:02},000 --> 00:00:{n + 1:02},000\n{line}\n\n" for n, line in enumerate(lines))
    search = _tools(plugin, _write(tmp_path / "a.srt", text))["subtitles_search"]
    def found(query):
        return [m["cue"] for m in search(query=query)["matches"]]
    assert found("我爱") == [1] and found("你") == [1] and found("がっこう") == [2] and found("かっこう") == found("か") == []
    assert found("unlu sair") == [3] and found("НИЧЕГО") == [4] and found("여러분") == [5] and found("녕하") == found("아") == []
    assert found("여러분 end") == [5]  # music between them is not a word
    assert search(query="여러분 end")["matches"][0]["to"] == "00:00:07.000"
    assert "letters or digits" in search(query="?!")["error"]


def test_search_pages_and_files(plugin, tmp_path):
    for name in ("a", "b"):
        _write(tmp_path / f"{name}.srt", "".join(f"00:00:{n:02},000 --> 00:00:{n:02},900\nno no {n}\n\n" for n in range(5)))
    search = _tools(plugin, tmp_path)["subtitles_search"]
    out = search(query="no", limit=3, offset=9)
    assert out["total"] == 20 and [(m["file"], m["cue"]) for m in out["matches"]] == [("a.srt", 5), ("b.srt", 1), ("b.srt", 1)]
    assert out["by_file"] == {"a.srt": 10, "b.srt": 10} and out["next_offset"] == 12
    assert "next_offset" not in search(query="no", limit=10, offset=10)
    assert search(query="no no")["total"] == 10
    _write(tmp_path / "c.srt", "00:01 --> 00:02\nno no no no")
    assert search(query="no no", file="c.srt")["total"] == 2  # matches do not overlap


# --- subtitles_read --------------------------------------------------------------------------------------

def test_read(tools):
    out = tools["subtitles_read"](file="film")
    assert out["file"] == "Film/Film.en.srt" and out["ends_at"] == "00:05:01.000" and out["total"] == 4
    assert out["cues"][1] == "00:00:25.000 Look Celia, we have to / follow our passions;"
    assert [c[:12] for c in tools["subtitles_read"](file="film", **{"from": "24", "to": "0:27"})["cues"]] == [
        "00:00:23.000", "00:00:25.000"]
    assert [c[:12] for c in tools["subtitles_read"](file="film", **{"from": "0:24.5", "to": "0:27.001"})["cues"]] == [
        "00:00:25.000", "00:00:27.000"]
    page = tools["subtitles_read"](file="film", limit=2, offset=1)
    assert len(page["cues"]) == 2 and page["next_offset"] == 3
    assert "next_offset" not in tools["subtitles_read"](file="film", limit=4)
    assert tools["subtitles_read"](file="weekly")["cues"][0] == "00:00:01.000 Ann Lee: Hello & welcome, everyone"


@pytest.mark.parametrize("text, expected", [("1:02:03", 3723000), ("12:30", 750000), ("00:12:30,5", 750500), ("90", 90000),
                                            ("0:0:1.25", 1250), ("75:00", 4500000)])
def test_moments(library, text, expected):
    assert library.moment(text) == expected


# --- subtitles_check -------------------------------------------------------------------------------------

BAD = """1
00:00:10,000 --> 00:00:12,000
First

2
00:00:11,500 --> 00:00:13,000
Second

3
00:00:05,000 --> 00:00:06,000
Third

4
00:00:20,000 --> 00:00:19,000
Fourth

5
00:00:21,000 --> 00:00:22,000

6
00:00:23,000 --> 00:00:24,000
A line that is much longer than anyone can read in one second

7
00:00:25,000 --> 00:00:25,500
One
Two
Three

8
00:00:30,000 --> 00:00:38,000
Slow

9
00:00:40,000 --> 00:00:41,000
今天天气非常好我们去公园
"""


def test_check(plugin, tmp_path):
    check = _tools(plugin, _write(tmp_path / "bad.srt", BAD))["subtitles_check"]
    out = check()
    assert [(f["kind"], f["cue"], f["line"], f["message"]) for f in out["findings"]] == [
        ("overlap", 2, 6, "starts 0.500 s before cue 1 ends"),
        ("out_of_order", 3, 10, "starts before cue 2, which comes first in the file"),
        ("ends_before_start", 4, 14, "ends at 00:00:19.000, not after its start"), ("empty", 5, 18, "has no text")]
    assert out["counts"] == {"too_fast": 3, "overlap": 1, "out_of_order": 1, "ends_before_start": 1, "empty": 1,
                             "long_line": 1, "too_short": 1, "many_lines": 1, "too_long": 1}
    assert out["total"] == 4 and out["files"] == [{"file": "bad.srt", "cues": 9, **out["counts"]}]
    style = {f["kind"] + str(f["cue"]): f["message"] for f in check(style=True)["findings"][4:]}
    assert style == {"too_fast6": "61.0 characters a second; 20 is a usual limit",
                     "long_line6": "a line of 61 characters; 42 is a usual limit", "too_fast7": "22.0 characters a second; 20 is a usual limit",
                     "too_short7": "shown for 0.500 s", "many_lines7": "3 lines", "too_long8": "shown for 8.0 s",
                     "too_fast9": "24.0 characters a second; 20 is a usual limit"}
    assert [f["cue"] for f in check(kind="too_fast", limit=2, offset=1)["findings"]] == [7, 9]
    page = check(limit=2, offset=1)
    assert len(page["findings"]) == 2 and page["next_offset"] == 3 and "next_offset" not in check(limit=4)
    assert out["findings"][0]["at"] == "00:00:11.500" and out["findings"][0]["text"] == "Second"


def test_check_of_good_rolling_and_mistaken_files(plugin, tools, tmp_path):
    out = tools["subtitles_check"](style=True)
    weekly = [(f["kind"], f["line"]) for f in out["findings"] if f["file"] == "meetings/weekly.vtt"]
    assert weekly == [("unreadable", 19), ("too_long", 14), ("overlap", 21)]
    assert "1 files have captions that roll up" in out["note"] and not any("Talk" in f["file"] for f in out["files"])
    wrong = _tools(plugin, _write(tmp_path / "x/a.vtt", FILM), _write(tmp_path / "x/b.srt", "nothing"))["subtitles_check"]()
    assert wrong["problems"] == ["a.vtt: does not start with WEBVTT, so browsers do not load it; read as SubRip",
                                 "b.srt: no cues in it"]


def test_overlaps_are_seen_past_short_cues(cues, library):
    long = cues.read("00:10 --> 00:20\na\n\n00:12 --> 00:13\nb\n\n00:15 --> 00:16\nc\n\n00:17 --> 00:14\nd\n\n00:20 --> 00:21\ne")
    assert [(kind, cue.number) for kind, _, cue, _ in library.mistakes(long) if kind in library.TIMING] == [
        ("overlap", 2), ("overlap", 3), ("ends_before_start", 4)]


def test_exact_limits_are_fine(cues, library):
    line = "x" * 40
    fine = cues.read(f"00:00:01,000 --> 00:00:03,000\n{line}\n\n00:00:03,000 --> 00:00:03,833\na\n\n00:00:04,000 --> 00:00:11,000\n{'y' * 42}\nb")
    assert list(library.mistakes(fine)) == []


@pytest.mark.parametrize("tool, args, message", [
    ("subtitles_search", {}, "query: Field required"), ("subtitles_search", {"query": " "}, "query: Field required"),
    ("subtitles_search", {"query": 3}, "query: Input should be a valid string"), ("subtitles_search", {"query": "x" * 301}, "at most 300"),
    ("subtitles_search", {"query": "a", "context": 11}, "context: Input should be less than or equal to 10"),
    ("subtitles_search", {"query": "a", "limit": True}, "limit: Input should be a valid integer"),
    ("subtitles_search", {"query": "a", "file": "nope"}, "no configured file has 'nope' in its name"),
    ("subtitles_read", {}, "file: Field required"), ("subtitles_read", {"file": "e"}, "several files match"),
    ("subtitles_read", {"file": "film", "from": "noon"}, "from: write a time as"),
    ("subtitles_read", {"file": "film", "from": "2:00", "to": "1:00"}, "to must be after from"),
    ("subtitles_check", {"kind": "spelling"}, "kind: Input should be 'unreadable', "), ("subtitles_check", {"style": "yes"}, "style: Input should be a valid boolean"),
])
def test_bad_arguments(tools, tool, args, message):
    assert message in tools[tool](**args)["error"]


def test_errors_come_back_as_answers(tools, library, monkeypatch):
    assert tools["subtitles_check"](file="nope")["error"].startswith("no ")
    monkeypatch.setattr(library, "check", lambda *args: 1 / 0)
    assert tools["subtitles_check"]()["error"] == "subtitles_check failed: division by zero"


def test_empty_and_unknown_arguments_count_as_not_given(tools):
    plain = tools["subtitles_search"](query="jerk")
    assert plain["total"] == 2
    assert tools["subtitles_search"](query=" jerk ", speaker=None, file="", context=None, limit=20.0, offset=None, unknown=1) == plain
    assert tools["subtitles_read"](file=" talk ") == tools["subtitles_read"](file="talk")


def test_the_encoding_setting(plugin, tmp_path):
    path = _write(tmp_path / "a.srt", "00:00:01,000 --> 00:00:02,000\nGüle güle, ağaç".encode("cp1254"))
    assert "settings.encoding" in _tools(plugin, path, encoding="zlib")["subtitles_check"]()["error"]
    assert "settings.encoding" in _tools(plugin, path, encoding=5)["subtitles_check"]()["error"]
    out = _tools(plugin, path, encoding="windows-1254")["subtitles_search"](query="ağaç")
    assert out["total"] == 1 and "1 files are not UTF-8; they were read as cp1254" in out["problems"][0]
    assert _tools(plugin, path)["subtitles_search"](query="ağaç")["total"] == 0
    wide = _write(tmp_path / "wide.srt", "00:00:01,000 --> 00:00:02,000\nağaç".encode("utf-16"))
    out = _tools(plugin, wide)["subtitles_search"](query="ağaç")
    assert out["total"] == 1 and "problems" not in out


# --- Files, safety and limits ----------------------------------------------------------------------------

HELLO = "00:00:01,000 --> 00:00:02,000\nhello"


def test_files_hidden_folders_and_links(plugin, tmp_path):
    cue = "00:00:01,000 --> 00:00:02,000\n{}"
    for place in ("a/x/s.srt", "b/x/s.srt", "a/.hidden/s.srt", "a/.s.srt", "a/s.txt", "outside/s.srt"):
        _write(tmp_path / place, cue.format(f"said in {place}"))
    (tmp_path / "a/link.srt").symlink_to(tmp_path / "outside/s.srt")
    (tmp_path / "a/linked").symlink_to(tmp_path / "outside", target_is_directory=True)
    single = _write(tmp_path / "c/any.name", cue.format("said in c"))
    tools = _tools(plugin, tmp_path / "a", tmp_path / "b", single, tmp_path / "a", tmp_path / "missing")
    out = tools["subtitles_search"](query="said in")
    assert [m["file"] for m in out["matches"]] == ["x/s.srt", "b/x/s.srt", "any.name"]
    assert out["problems"] == [f"{tmp_path / 'missing'}: no such file or folder"]
    for name in (".hidden", ".s.srt", "link", "outside", str(single)):
        assert "no configured file" in tools["subtitles_read"](file=name)["error"]
    assert tools["subtitles_read"](file="x/s.srt")["cues"] == ["00:00:01.000 said in a/x/s.srt"]  # its exact name


def test_what_the_settings_name_is_read_whatever_its_name(plugin, tmp_path):
    """Folders are filtered inside; a file or folder the user names is not, also when it is hidden or a link."""
    any_name, hidden = _write(tmp_path / "1/any.data", HELLO), _write(tmp_path / "2/.s.srt", HELLO)
    link, linked, dotted = tmp_path / "l.data", tmp_path / "linked", tmp_path / ".dotted"
    link.symlink_to(_write(tmp_path / "3/s.srt", HELLO))
    linked.symlink_to(_write(tmp_path / "4/s.srt", HELLO).parent, target_is_directory=True)
    for name in ("s.srt", ".s.srt", "s.data", ".in/s.srt"):
        _write(dotted / name, HELLO)
        _write(tmp_path / "4" / name, HELLO)
    (dotted / "link.srt").symlink_to(tmp_path / "3/s.srt")
    out = _tools(plugin, any_name, hidden, link, dotted, linked)["subtitles_search"](query="hello")
    assert [m["file"] for m in out["matches"]] == ["any.data", ".s.srt", "l.data", "s.srt", "linked/s.srt"]
    assert "problems" not in out


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes on this system")
def test_a_named_pipe_is_reported_and_never_waited_for(plugin, tmp_path):
    _write(tmp_path / "a/x.srt", HELLO)
    os.mkfifo(tmp_path / "a/pipe.srt")
    tools, done = _tools(plugin, tmp_path / "a"), {}
    calls = {"subtitles_search": {"query": "hello"}, "subtitles_check": {}}

    def call():
        done.update({name: tools[name](**args) for name, args in calls.items()})

    thread = threading.Thread(target=call, daemon=True)  # opening the pipe would wait for a writer
    thread.start()
    thread.join(10)
    assert done, "a tool waits for the pipe"
    for out in done.values():
        assert out["files_read"] == 1 and out["problems"] == ["pipe.srt: not a regular file, not read"]


def test_reads_nothing_else_and_writes_nothing(plugin, folder, monkeypatch):
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file()}

    def no_network(*args, **kwargs):
        raise AssertionError("network used")
    monkeypatch.setattr(socket, "socket", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    tools = _tools(plugin, folder)
    assert tools["subtitles_search"](query="jerk")["total"] == 2 and tools["subtitles_read"](file="film")["total"] == 4
    assert tools["subtitles_check"]()["total"] == 2
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file()} == before


def test_limits(plugin, cues, library, folder, monkeypatch):
    def problems():
        return " | ".join(_tools(plugin, folder)["subtitles_check"](style=True).get("problems", []))
    monkeypatch.setattr(cues, "MAX_CUES", 2)
    out = _tools(plugin, folder)["subtitles_check"]()
    assert out["cues_read"] == 6 and sum("only the first 2 cues" in f["message"] for f in out["findings"]) == 3
    monkeypatch.setattr(cues, "MAX_CUES", 1000)
    monkeypatch.setattr(cues, "MAX_CUE_CHARS", 5)
    assert cues.read(FILM).cues[1].lines == ["Look"]
    monkeypatch.setattr(cues, "MAX_CUE_CHARS", 1000)
    monkeypatch.setattr(cues, "MAX_PROBLEMS", 2)
    assert len(cues.read("x --> y\n" * 9).problems) == 2
    monkeypatch.setattr(library, "MAX_FILES", 1)
    assert "only the first 1 files are used" in problems()
    monkeypatch.setattr(library, "MAX_FILES", 100)
    monkeypatch.setattr(library, "WALK_BUDGET", 1)
    assert f"{folder}: stopped looking after 1 folders" in problems()
    monkeypatch.setattr(library, "WALK_BUDGET", 100)
    monkeypatch.setattr(library, "MAX_FILE_BYTES", 400)
    assert "larger than" in problems()
    monkeypatch.setattr(library, "MAX_FILE_BYTES", 10**6)
    monkeypatch.setattr(library, "MAX_CALL_BYTES", 700)
    assert "MB in all" in problems()
    monkeypatch.setattr(library, "MAX_CALL_BYTES", 10**9)
    monkeypatch.setattr(library, "MAX_SECONDS", -1)
    assert "more than -1 s" in problems()


def test_long_answers_are_shortened(plugin, library, tmp_path):
    text = "".join(f"00:00:{n % 60:02},000 --> 00:00:{n % 60:02},500\n{'word ' * 60}\n\n" for n in range(1000))
    out = _tools(plugin, _write(tmp_path / "a.srt", text))["subtitles_read"](file="a.srt", limit=1000)
    assert len(json.dumps(out, ensure_ascii=False)) <= library.MAX_RESULT and "shortened" in out


def test_hostile_files_stay_fast(plugin, tmp_path):
    timing = "00:00:01,000 --> 00:00:02,000\n"
    hostile = {
        "arrows.srt": "-->\n" * 300_000, "short.srt": "00:00:01,000 -> 00:00:02,000\n" * 50_000, "cues.srt": timing * 60_000,
        "spaces.srt": " " * 1_000_000 + "-->" + " " * 1_000_000, "digits.srt": "1" * 1_000_000 + " --> " + "1" * 1_000_000,
        "tags.srt": timing + "<" * 500_000 + "<a" * 300_000, "braces.srt": timing + "{\\" * 500_000, "numbers.srt": "1\n\n" * 400_000 + timing,
        "blank.srt": timing + "\n" * 1_000_000 + timing, "text.srt": timing + "word " * 400_000, "nul.srt": "\0" * 1_000_000,
        "tags.vtt": "WEBVTT\n\n00:01.000 --> 00:02.000\n" + "<v " * 300_000, "entities.vtt": "WEBVTT\n\n00:01.000 --> 00:02.000\n" + "&#x" * 300_000,
        "blocks.vtt": "WEBVTT\n\n" + "a\n\n" * 300_000, "ids.vtt": "WEBVTT\n\n" + "a\n" * 500_000 + "00:01.000 --> 00:02.000",
        "hours.vtt": "WEBVTT\n\n" + "9" * 100_000 + ":00:00.000 --> 00:02.000\na", "same.vtt": "WEBVTT\n\n" + "00:01.000 --> 00:01.000\nno\n\n" * 50_000,
    }
    for name, text in hostile.items():
        _write(tmp_path / f"h/{name}", text)
    tools = _tools(plugin, tmp_path / "h")
    start = time.monotonic()
    answers = [tools["subtitles_search"](query="word word", limit=100), tools["subtitles_search"](query="no", limit=100, context=10),
               tools["subtitles_check"](style=True, limit=200), tools["subtitles_read"](file="text.srt")]
    assert time.monotonic() - start < 60
    assert all("error" not in out for out in answers) and answers[0]["files_read"] == len(hostile)
    assert all(len(json.dumps(out, ensure_ascii=False)) < 125_000 for out in answers)


# --- Real files ------------------------------------------------------------------------------------------

def _real_files():
    roots = [Path(p) for p in os.environ.get("SUBTITLE_SEARCH_REAL", "").split(os.pathsep) if p]
    return sorted({p for root in roots for p in ([root] if root.is_file() else root.rglob("*.srt"))})


@pytest.mark.skipif(not _real_files(), reason="set SUBTITLE_SEARCH_REAL to compare real files with the srt package")
def test_real_files_agree_with_srt(cues):
    srt = pytest.importorskip("srt")
    compared = files = refused = 0
    for path in _real_files():
        text, _ = cues.decode(path.read_bytes(), "cp1252")
        try:
            theirs = list(srt.parse(text))
        except srt.SRTParseError:
            refused += 1
            continue
        mine = cues.read(text).cues
        assert [(c.start, c.end, " ".join(c.lines)) for c in mine] == [
            (round(s.start.total_seconds() * 1000), round(s.end.total_seconds() * 1000),
             " ".join(re.sub(r"</?[A-Za-z][^<>]*>|\{\\[^{}]*\}", "", s.content).split())) for s in theirs], path
        compared, files = compared + len(mine), files + 1
    print(f"\n{compared} subtitles of {files} files agree; srt refuses {refused} files")
    assert compared
