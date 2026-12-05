"""Revision-stamped variable values, media handles, and their validation helpers."""

from __future__ import annotations

import base64
import re
from typing import Any

import msgspec

from marimo_export.values import MAX_SELECTOR_BYTES, MAX_SELECTOR_STEPS, is_text, normalize_accept

from ._connection import HostError


class Revision(msgspec.Struct, frozen=True):
    execution_id: str
    update: int


class ValueMedia(msgspec.Struct, frozen=True):
    mimetype: str
    data: str
    width: int | None = None
    height: int | None = None

    def decoded(self) -> bytes:
        """Return the media's bytes: UTF-8 text, or base64 data that may be a data URL."""
        if is_text(self.mimetype):
            return self.data.encode("utf-8")
        data = self.data
        if data.startswith("data:"):
            head, sep, data = data.partition(",")
            if not sep or head.lower() != f"data:{self.mimetype};base64":
                raise HostError("invalid-response", "The host returned an invalid binary data URL.")
        try:
            return base64.b64decode(data, validate=True)
        except ValueError as error:
            raise HostError(
                "invalid-response", "The host returned invalid base64 media."
            ) from error


class MediaHandle(msgspec.Struct, frozen=True):
    media_id: str
    mimetype: str
    size: int
    width: int | None = None
    height: int | None = None


class ValueRead(msgspec.Struct, frozen=True):
    """A variable's media at a revision.

    `accepted` names the accept entry that produced `content`: its concrete
    media type for data, or `*/*` for the display form.
    """

    variable_id: str
    revision: Revision
    content: ValueMedia | MediaHandle
    accepted: str

    def __post_init__(self) -> None:
        if self.accepted not in ("*/*", self.content.mimetype):
            raise HostError(
                "invalid-response", "The value reader answered another type than it accepted."
            )


def pointer_tokens(text: str) -> tuple[str, ...]:
    if not isinstance(text, str) or len(text.encode()) > MAX_SELECTOR_BYTES:
        raise ValueError("A value pointer must be bounded UTF-8 text.")
    if not text:
        return ()
    if not text.startswith("/") or re.search("~(?![01])", text):
        raise ValueError("A value pointer must be an RFC 6901 JSON Pointer.")
    tokens = tuple(t.replace("~1", "/").replace("~0", "~") for t in text[1:].split("/"))
    if len(tokens) > MAX_SELECTOR_STEPS:
        raise ValueError("The value pointer has too many steps.")
    return tokens


def variable_revision(row: dict[str, Any]) -> Revision:
    try:
        return msgspec.convert(row["revision"], type=Revision)
    except (KeyError, msgspec.ValidationError) as error:
        raise HostError("invalid-response", "The variable has an invalid revision.") from error


def media_dimensions(row: dict[str, Any]) -> tuple[int | None, int | None]:
    width, height = row.get("width"), row.get("height")
    for dim in (width, height):
        if dim is not None and (type(dim) is not int or dim < 0):
            raise HostError("invalid-response", "The host returned invalid display dimensions.")
    return width, height


def media_type(row: dict[str, Any]) -> str:
    try:
        (mime,) = normalize_accept((row["mimetype"],))
    except (KeyError, TypeError, ValueError) as error:
        raise HostError("invalid-response", "The host returned an invalid media type.") from error
    if mime == "*/*":
        raise HostError("invalid-response", "The host returned an invalid media type.")
    return mime


def wire_budget(max_bytes: int) -> int:
    # JSON can use six ASCII bytes for one control character. Handles and
    # revision metadata also need room when the selected value is empty.
    return min(max_bytes * 6 + 65536, 2**53 - 1)


def inline_media(
    row: dict[str, Any], max_bytes: int, width: int | None = None, height: int | None = None
) -> ValueMedia:
    data = row.get("data")
    if not isinstance(data, str):
        raise HostError("invalid-response", "The host returned invalid media data.")
    mime = media_type(row)
    if is_text(mime):
        size = len(data.encode())
    else:
        prefix = f"data:{mime};base64,"
        encoded = data[len(prefix) :] if data[: len(prefix)].lower() == prefix else data
        if len(encoded) > ((max_bytes + 2) // 3) * 4:
            raise HostError("too-large", "The host media exceeds the read limit.")
        try:
            size = len(base64.b64decode(encoded, validate=True))
        except ValueError:
            raise HostError("invalid-response", "The host returned invalid base64 media.") from None
    if size > max_bytes:
        raise HostError("too-large", "The host media exceeds the read limit.")
    return ValueMedia(mime, data, width, height)
