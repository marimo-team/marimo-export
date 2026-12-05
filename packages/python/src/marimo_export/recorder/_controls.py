"""Find the controls that captured output displays, and refuse password controls."""

from __future__ import annotations

import json
from html.parser import HTMLParser

from marimo_export.host import HostError
from marimo_export.values import is_text

_MAX_DEPTH = 256


class _Controls(HTMLParser):
    def __init__(self, found: set[str], depth: int) -> None:
        super().__init__(convert_charrefs=True)
        self.found = found
        self._depth = depth
        self._wrappers: list[str | None] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "marimo-ui-element":
            self._wrappers.append(attributes.get("object-id"))
        elif tag.startswith("marimo-") and self._wrappers:
            if attributes.get("data-kind") in {'"password"', "password"}:
                raise HostError("sensitive-input", "A password control cannot be recorded.")
            object_id = self._wrappers[-1]
            if object_id and tag != "marimo-file":
                self.found.add(object_id)
        if tag == "input" and (attributes.get("type") or "").lower() == "password":
            raise HostError("sensitive-input", "A password control cannot be recorded.")
        for name, value in attrs:
            if value and name.startswith("data-") and "<marimo-ui-element" in value:
                try:
                    nested = json.loads(value)
                except ValueError:
                    nested = value
                value_controls(nested, self.found, self._depth + 1)

    def handle_endtag(self, tag: str) -> None:
        if tag == "marimo-ui-element" and self._wrappers:
            self._wrappers.pop()


def _html_controls(text: str, found: set[str], depth: int = 0) -> None:
    parser = _Controls(found, depth)
    parser.feed(text)
    parser.close()


def value_controls(value: object, found: set[str], depth: int = 0) -> None:
    """Add the object IDs of the controls that HTML strings in `value` display to `found`."""
    if depth > _MAX_DEPTH:
        raise HostError("too-large", "Nested notebook output exceeds the recording depth limit.")
    if isinstance(value, str):
        if "<marimo-ui-element" in value:
            _html_controls(value, found, depth)
    elif isinstance(value, dict):
        for item in value.values():
            value_controls(item, found, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            value_controls(item, found, depth + 1)


def media_controls(data: bytes, mimetype: str, found: set[str]) -> None:
    """Add the object IDs of the controls that `data` displays to `found`.

    Raises `sensitive-input` when the output shows a password control.
    """
    if not is_text(mimetype):
        return
    if mimetype in {"text/html", "image/svg+xml", "application/vnd.marimo+traceback"}:
        _html_controls(data.decode("utf-8"), found)
    elif mimetype in {"application/json", "application/vnd.marimo+mimebundle"} or mimetype.endswith(
        "+json"
    ):
        value_controls(json.loads(data), found)
