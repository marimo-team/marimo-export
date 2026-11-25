"""Find the local marimo files referenced by captured output."""

from __future__ import annotations

import html
import json
import posixpath
import re
from collections.abc import Iterator
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from marimo_export.host import HostError
from marimo_export.values import _is_text as text_media

_LOCAL = re.compile(r"""(?:^|(?<=[\s('",=]))((?:\./|/)?(?:@file|public)/[^\s"'<>)\\,]+)""")
_CSS = re.compile(
    r"""url\(\s*(?:'([^']*)'|"([^"]*)"|([^)]*?))\s*\)|@import\s+['"]([^'"]+)['"]""",
    re.IGNORECASE,
)
_URL_ATTRIBUTES = frozenset({"src", "href", "xlink:href", "poster", "data", "action", "formaction"})


def _logical(url: str, parent: str | None = None) -> str | None:
    url = url.strip()
    if not url or url.startswith(("#", "//", "data:")):
        return None
    parts = urlsplit(url)
    if parts.scheme or parts.netloc or not parts.path:
        return None
    path = unquote(parts.path, errors="strict")
    for root in ("public/", "@file/"):
        for prefix in ("./", "/", ""):
            if path.startswith(prefix + root):
                candidate = path[len(prefix) :]
                if any(piece in {"", ".", ".."} for piece in candidate.split("/")):
                    raise HostError("invalid-file", f"Invalid local notebook file: {url!r}.")
                return candidate
    if parent is None or not parent.startswith("public/") or path.startswith("/"):
        return None
    member = posixpath.normpath(posixpath.join(posixpath.dirname(parent), path))
    if not member.startswith("public/"):
        raise HostError("invalid-file", "A file URL leaves the notebook's public directory.")
    return member


class _HTMLFiles(HTMLParser):
    def __init__(self, control_ids: set[str], depth: int = 0) -> None:
        super().__init__(convert_charrefs=True)
        self.control_ids = control_ids
        self._depth = depth
        self._wrappers: list[str | None] = []
        self.urls: list[str] = []
        self._style = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._style = tag == "style"
        attributes = dict(attrs)
        if tag == "marimo-ui-element":
            self._wrappers.append(attributes.get("object-id"))
        elif tag.startswith("marimo-") and self._wrappers:
            if attributes.get("data-kind") in {'"password"', "password"}:
                raise HostError("sensitive-input", "A password control cannot be recorded.")
            object_id = self._wrappers[-1]
            if object_id and tag != "marimo-file":
                self.control_ids.add(object_id)
        if tag == "input" and (attributes.get("type") or "").lower() == "password":
            raise HostError("sensitive-input", "A password control cannot be recorded.")
        for name, value in attrs:
            if not value:
                continue
            if name in _URL_ATTRIBUTES and (name != "data" or tag == "object"):
                self.urls.append(value)
            elif name == "style":
                self.urls.extend(_css_files(value))
            elif name == "srcset":
                self.urls.extend(part.split()[0] for part in value.split(",") if part.strip())
            elif name.startswith("data-"):
                self.urls.extend(match[1] for match in _LOCAL.finditer(value))
                if "<marimo-ui-element" in value:
                    try:
                        nested = json.loads(value)
                    except ValueError:
                        nested = value
                    self.urls.extend(
                        data_files(nested, control_ids=self.control_ids, depth=self._depth + 1)
                    )

    def handle_data(self, data: str) -> None:
        if self._style:
            self.urls.extend(_css_files(data))

    def handle_endtag(self, tag: str) -> None:
        if tag == "style":
            self._style = False
        elif tag == "marimo-ui-element" and self._wrappers:
            self._wrappers.pop()


def _css_files(text: str) -> Iterator[str]:
    for match in _CSS.finditer(text):
        yield next(group for group in match.groups() if group is not None)


def data_files(
    value: object, *, control_ids: set[str] | None = None, depth: int = 0
) -> Iterator[str]:
    if depth > 256:
        raise HostError("too-large", "Nested notebook resources exceed the recording depth limit.")
    if isinstance(value, str):
        if "<marimo-ui-element" in value:
            parser = _HTMLFiles(control_ids if control_ids is not None else set(), depth)
            parser.feed(value)
            parser.close()
            for url in parser.urls:
                if (path := _logical(url)) is not None:
                    yield path
        for match in _LOCAL.finditer(html.unescape(value)):
            if (path := _logical(match[1])) is not None:
                yield path
    elif isinstance(value, dict):
        for item in value.values():
            yield from data_files(item, control_ids=control_ids, depth=depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from data_files(item, control_ids=control_ids, depth=depth + 1)


def media_files(
    data: bytes, mimetype: str, *, parent: str | None = None, control_ids: set[str] | None = None
) -> Iterator[str]:
    if not text_media(mimetype):
        return
    if mimetype == "application/vnd.marimo+mimebundle":
        yield from data_files(json.loads(data), control_ids=control_ids)
        return
    if mimetype == "application/vnd.marimo+traceback":
        mimetype = "text/html"
    if mimetype not in {"text/css", "text/html", "image/svg+xml", "text/markdown"} and not (
        mimetype == "application/json"
        or mimetype.endswith("+json")
        or mimetype == "application/javascript"
    ):
        return
    text = data.decode("utf-8")
    if mimetype in {"text/html", "image/svg+xml"}:
        parser = _HTMLFiles(control_ids if control_ids is not None else set())
        parser.feed(text)
        parser.close()
        urls = iter(parser.urls)
    elif mimetype == "text/css":
        urls = _css_files(text)
    elif mimetype == "application/json" or mimetype.endswith("+json"):
        yield from data_files(json.loads(text), control_ids=control_ids)
        return
    else:
        urls = (match[1] for match in _LOCAL.finditer(text))
    for url in urls:
        if (path := _logical(url, parent)) is not None:
            yield path
