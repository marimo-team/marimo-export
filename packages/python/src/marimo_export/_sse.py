from __future__ import annotations

import re
from dataclasses import dataclass

_MAX_EVENT_NAME_BYTES = 128
_MAX_DATA_LINES = 4096
_LINE_END = re.compile(rb"\r\n|\r|\n")


class SSEError(ValueError):
    """Raised when a server-sent event stream violates its bounds."""


class SSESizeError(SSEError):
    """An event exceeds the caller's byte budget."""


@dataclass(frozen=True)
class SSEEvent:
    """One dispatched event. `id` is the event's own `id` field, or None.

    Host events that carry no `id` are not resume points, so the recorder keeps
    each event's cursor as sent instead of inheriting the previous one.
    """

    event: str
    data: str
    id: str | None = None


class SSEParser:
    """Incrementally parse bounded UTF-8 server-sent events."""

    def __init__(self, maximum_event_bytes: int) -> None:
        if (
            isinstance(maximum_event_bytes, bool)
            or not isinstance(maximum_event_bytes, int)
            or maximum_event_bytes <= 0
        ):
            raise ValueError("maximum_event_bytes must be a positive integer.")
        self._maximum = maximum_event_bytes
        self._buffer = bytearray()
        self._scanned = 0
        self._event = b""
        self._id: bytes | None = None
        self._data: list[bytes] = []
        self._data_bytes = 0
        self._event_wire_bytes = 0
        self._closed = False

    def feed(self, chunk: bytes) -> tuple[SSEEvent, ...]:
        if self._closed:
            raise SSEError("The server-sent event parser is closed.")
        if not isinstance(chunk, bytes):
            raise TypeError("SSE chunks must be bytes.")
        if b"\0" in chunk:
            raise SSEError("Kernel stream contains a NUL byte.")
        self._buffer.extend(chunk)
        events = self._lines(final=False)
        if self._event_wire_bytes + len(self._buffer) > self._maximum:
            raise SSESizeError("Kernel event exceeded the transport limit.")
        return events

    def close(self) -> tuple[SSEEvent, ...]:
        """Finish the stream and discard an event without its blank line."""

        if self._closed:
            return ()
        self._closed = True
        events = self._lines(final=True)
        self._buffer.clear()
        self._reset()
        return events

    def _lines(self, *, final: bool) -> tuple[SSEEvent, ...]:
        events: list[SSEEvent] = []
        while True:
            match = _LINE_END.search(self._buffer, self._scanned)
            if match is None:
                self._scanned = len(self._buffer)
                return tuple(events)
            end = match.end()
            if match.group() == b"\r" and end == len(self._buffer) and not final:
                # The next chunk may complete this CRLF.
                self._scanned = match.start()
                return tuple(events)
            self._scanned = 0
            line = bytes(self._buffer[: match.start()])
            del self._buffer[:end]
            event = self._line(line, wire_bytes=end)
            if event is not None:
                events.append(event)

    def _line(self, line: bytes, *, wire_bytes: int) -> SSEEvent | None:
        if not line:
            if not self._data:
                self._reset()
                return None
            event_bytes = self._event or b"message"
            try:
                event = event_bytes.decode("utf-8", errors="strict")
                event_id = self._id.decode("utf-8") if self._id is not None else None
                data = b"\n".join(self._data).decode(
                    "utf-8",
                    errors="strict",
                )
            except UnicodeDecodeError as error:
                raise SSEError("Kernel stream contains invalid UTF-8.") from error
            self._reset()
            return SSEEvent(event=event, data=data, id=event_id)

        self._event_wire_bytes += wire_bytes
        if self._event_wire_bytes > self._maximum:
            raise SSESizeError("Kernel event exceeded the transport limit.")

        if line.startswith(b":"):
            return None
        field, separator, value = line.partition(b":")
        if separator and value.startswith(b" "):
            value = value[1:]
        if field == b"event":
            if not value or len(value) > _MAX_EVENT_NAME_BYTES:
                raise SSEError("Kernel event name is invalid.")
            self._event = value
        elif field == b"id":
            self._id = value
        elif field == b"data":
            if len(self._data) == _MAX_DATA_LINES:
                raise SSEError("Kernel event has too many data lines.")
            next_bytes = self._data_bytes + len(value)
            if self._data:
                next_bytes += 1
            if next_bytes > self._maximum:
                raise SSESizeError("Kernel event exceeded the transport limit.")
            self._data.append(value)
            self._data_bytes = next_bytes
        return None

    def _reset(self) -> None:
        self._id = None
        self._event = b""
        self._data = []
        self._data_bytes = 0
        self._event_wire_bytes = 0
