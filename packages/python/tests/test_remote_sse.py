from __future__ import annotations

from itertools import pairwise

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from marimo_export._sse import SSEError, SSEEvent, SSEParser

_TEXT = st.text(
    st.characters(codec="utf-8", exclude_characters="\0\r\n", exclude_categories=("Cs",)),
    max_size=12,
)
_NAMES = st.text(
    st.characters(codec="ascii", exclude_characters="\0\r\n:", min_codepoint=33), min_size=1
).filter(lambda name: name.strip() == name)
_EVENTS = st.lists(
    st.builds(
        SSEEvent,
        event=_NAMES | st.just("message"),
        data=st.lists(_TEXT, min_size=1, max_size=3).map("\n".join),
        id=st.none() | _TEXT,
    ),
    max_size=5,
)


def _encode(events: list[SSEEvent], newline: bytes, comments: list[str]) -> bytes:
    lines: list[str] = []
    for index, event in enumerate(events):
        if index < len(comments):
            lines.append(f":{comments[index]}")
        if event.id is not None:
            lines.append(f"id: {event.id}")
        lines.append(f"event: {event.event}")
        lines.extend(f"data: {line}" for line in event.data.split("\n"))
        lines.append("")
    return b"".join(line.encode() + newline for line in lines)


def _parse(chunks: list[bytes], maximum: int = 1024) -> tuple[SSEEvent, ...]:
    parser = SSEParser(maximum)
    events = [event for chunk in chunks for event in parser.feed(chunk)]
    return (*events, *parser.close())


def _split(payload: bytes, cuts: list[int]) -> list[bytes]:
    bounds = [0, *sorted({cut % (len(payload) + 1) for cut in cuts}), len(payload)]
    return [payload[start:end] for start, end in pairwise(bounds)]


@settings(max_examples=200)
@given(
    events=_EVENTS,
    newline=st.sampled_from([b"\n", b"\r\n", b"\r"]),
    comments=st.lists(_TEXT, max_size=5),
    cuts=st.lists(st.integers(min_value=0), max_size=8),
)
def test_chunked_streams_parse_to_the_events_they_encode(
    events: list[SSEEvent], newline: bytes, comments: list[str], cuts: list[int]
) -> None:
    payload = _encode(events, newline, comments)

    assert _parse(_split(payload, cuts)) == tuple(events)


@settings(max_examples=200)
@given(
    events=_EVENTS,
    newline=st.sampled_from([b"\n", b"\r\n", b"\r"]),
    cuts=st.lists(st.integers(min_value=0), max_size=8),
)
def test_events_before_a_stream_error_are_a_prefix_of_the_stream(
    events: list[SSEEvent], newline: bytes, cuts: list[int]
) -> None:
    payload = _encode(events, newline, []) + b"event: \n"
    parser = SSEParser(1024)
    seen: list[SSEEvent] = []
    with pytest.raises(SSEError, match="name"):
        for chunk in _split(payload, cuts):
            seen.extend(parser.feed(chunk))
        parser.close()

    assert seen == events[: len(seen)]


@settings(max_examples=100)
@given(
    events=_EVENTS,
    tail=st.sampled_from([b"data: partial", b"data: partial\n", b"event: x\ndata: y\r"]),
)
def test_an_unterminated_final_event_is_discarded(events: list[SSEEvent], tail: bytes) -> None:
    assert _parse([_encode(events, b"\n", []) + tail]) == tuple(events)


def test_event_ids_belong_to_the_event_that_carries_them() -> None:
    payload = b"id: 7\ndata: {}\n\ndata: {}\n\n"

    assert _parse([payload]) == (
        SSEEvent(event="message", data="{}", id="7"),
        SSEEvent(event="message", data="{}"),
    )


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b"data: bad\0value\n\n", "NUL"),
        (b"event: \ndata: value\n\n", "name"),
        (b"event: stdout\ndata: \xff\n\n", "UTF-8"),
    ],
)
def test_parser_rejects_malformed_streams(payload: bytes, message: str) -> None:
    parser = SSEParser(1024)
    with pytest.raises(SSEError, match=message):
        parser.feed(payload)


def test_parser_bounds_an_incomplete_event() -> None:
    parser = SSEParser(8)

    with pytest.raises(SSEError, match="transport limit"):
        parser.feed(b"x" * 9)


def test_parser_bounds_complete_comment_and_unknown_fields() -> None:
    comment = SSEParser(8)
    with pytest.raises(SSEError, match="transport limit"):
        comment.feed(b":123456789\n")

    unknown = SSEParser(16)
    with pytest.raises(SSEError, match="transport limit"):
        unknown.feed(b"ignored: 123456\nignored: more\n")
