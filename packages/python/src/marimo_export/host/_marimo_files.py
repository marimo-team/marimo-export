"""Find the `public/` and `@file/` paths that marimo output references."""

from __future__ import annotations

import html
import json
import posixpath
import re
from collections.abc import Iterable, Iterator
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from marimo_export.values import is_text

from ._client import HostError, file_length

_LOCAL = re.compile(r"""(?:^|(?<=[\s('",=]))((?:\./|/)?(?:@file|public)/[^\s"'<>)\\,]+)""")
_CSS = re.compile(
    r"""url\(\s*(?:'([^']*)'|"([^"]*)"|([^)]*?))\s*\)|@import\s+['"]([^'"]+)['"]""",
    re.IGNORECASE,
)
_URL_ATTRIBUTES = frozenset({"src", "href", "xlink:href", "poster", "data", "action", "formaction"})
_MAX_DEPTH = 256
_PLAIN_URLS = frozenset({"text/markdown", "application/javascript"})
_BUNDLES = frozenset({"application/json", "application/vnd.marimo+mimebundle"})


def _logical(url: str, parent: str | None = None) -> str | None:
    url = url.strip()
    if not url or url.startswith(("#", "//", "data:")):
        return None
    parts = urlsplit(url)
    if parts.scheme or parts.netloc or not parts.path:
        return None
    try:
        path = unquote(parts.path, errors="strict")
    except UnicodeDecodeError as error:
        raise HostError("invalid-file", f"Invalid local notebook file: {url!r}.") from error
    for root in ("public/", "@file/"):
        for prefix in ("./", "/", ""):
            if path.startswith(prefix + root):
                return _readable(path[len(prefix) :], url)
    if parent is None or not parent.startswith("public/") or path.startswith("/"):
        return None
    member = posixpath.normpath(posixpath.join(posixpath.dirname(parent), path))
    if not member.startswith("public/"):
        raise HostError("invalid-file", "A file URL leaves the notebook's public directory.")
    return _readable(member, url)


def _readable(path: str, url: str) -> str:
    try:
        file_length(path)
    except ValueError as error:
        raise HostError("invalid-file", f"Invalid local notebook file: {url!r}.") from error
    return path


class _URLs(HTMLParser):
    def __init__(self, depth: int = 0) -> None:
        super().__init__(convert_charrefs=True)
        self._depth = depth
        self._style = False
        self.urls: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._style = tag == "style"
        for name, value in attrs:
            if not value:
                continue
            if name in _URL_ATTRIBUTES and (name != "data" or tag == "object"):
                self.urls.append(value)
            elif name == "style":
                self.urls.extend(_css_urls(value))
            elif name == "srcset":
                self.urls.extend(part.split()[0] for part in value.split(",") if part.strip())
            elif name.startswith("data-"):
                self.urls.extend(match[1] for match in _LOCAL.finditer(value))
                if "<marimo-ui-element" in value:
                    try:
                        nested = json.loads(value)
                    except ValueError:
                        nested = value
                    self.urls.extend(_data_paths(nested, self._depth + 1))

    def handle_data(self, data: str) -> None:
        if self._style:
            self.urls.extend(_css_urls(data))

    def handle_endtag(self, tag: str) -> None:
        if tag == "style":
            self._style = False


def _css_urls(text: str) -> Iterator[str]:
    for match in _CSS.finditer(text):
        yield next(group for group in match.groups() if group is not None)


def _html_urls(text: str, depth: int = 0) -> list[str]:
    parser = _URLs(depth)
    parser.feed(text)
    parser.close()
    return parser.urls


def _data_paths(value: object, depth: int = 0) -> Iterator[str]:
    if depth > _MAX_DEPTH:
        raise HostError("too-large", "Nested notebook resources exceed the recording depth limit.")
    if isinstance(value, str):
        if "<marimo-ui-element" in value:
            for url in _html_urls(value, depth):
                if (path := _logical(url)) is not None:
                    yield path
        for match in _LOCAL.finditer(html.unescape(value)):
            if (path := _logical(match[1])) is not None:
                yield path
    elif isinstance(value, dict):
        for item in value.values():
            yield from _data_paths(item, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _data_paths(item, depth + 1)


def references(data: bytes, mimetype: str, *, parent: str | None = None) -> Iterator[str]:
    """Yield the notebook file paths that `data` of media type `mimetype` references."""
    if not is_text(mimetype):
        return
    if mimetype in _BUNDLES or mimetype.endswith("+json"):
        yield from _data_paths(json.loads(data))
        return
    if mimetype == "application/vnd.marimo+traceback":
        mimetype = "text/html"
    if mimetype not in {"text/html", "image/svg+xml", "text/css"} | _PLAIN_URLS:
        return
    text = data.decode("utf-8")
    if mimetype in {"text/html", "image/svg+xml"}:
        urls: Iterable[str] = _html_urls(text)
    elif mimetype == "text/css":
        urls = _css_urls(text)
    else:
        urls = (match[1] for match in _LOCAL.finditer(text))
    for url in urls:
        if (path := _logical(url, parent)) is not None:
            yield path
