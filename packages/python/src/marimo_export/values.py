"""Select notebook values and represent them as data or display media.

A ``ValueSelector`` names a notebook definition followed by attribute and item
steps, such as ``report.rows[0]["total"]``. ``represent()`` converts a value to
the first media type in ``accept`` that the value supports. A concrete media
type asks for data, converted with caller ``Rules`` ahead of ``DEFAULT_RULES``,
and ``*/*`` asks for the value's display form. A ``Size`` draws a figure or
chart at the size a document places it. A ``Transform`` turns a selected value
into the value a host read represents.

This module imports only the Python standard library. A host can load its
source where marimo-export is not installed, such as a Pyodide worker.
Libraries such as NumPy, Polars, and plotting packages are used only for
values they created, found through ``sys.modules``. An Arrow table imports
PyArrow when the runtime has not loaded Polars.
"""

from __future__ import annotations

import base64
import binascii
import copy
import dataclasses
import datetime
import decimal
import enum
import hashlib
import inspect
import io
import json
import math
import os
import pathlib
import re
import sys
import traceback
import uuid
import warnings
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, NamedTuple, TypeVar, cast

MAX_SELECTOR_BYTES = 4_096
MAX_SELECTOR_STEPS = 64
MAX_ACCEPTED_MEDIA_TYPES = 32
MAX_SIZE_POINTS = 3_600
MAX_JSON_VALUES = 100_000

_MAX_JSON_DEPTH = 256

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_INDEX = re.compile(r"(?:0|[1-9][0-9]*)")
_MAX_INDEX = 2**53 - 1
_JSON_DECODER = json.JSONDecoder()
_MEDIA_TYPE = re.compile(r"[a-z0-9][a-z0-9!#$&^_.+-]{0,126}/[a-z0-9][a-z0-9!#$&^_.+-]{0,126}")


class SelectorError(ValueError):
    """A value selector does not follow the selector grammar."""


class SelectorStep(NamedTuple):
    """One attribute or item step after a selector's root."""

    kind: Literal["attribute", "item"]
    key: str | int


@dataclass(frozen=True, slots=True)
class ValueSelector:
    """An ASCII identifier root followed by attribute and item steps.

    ``ValueSelector('report.rows[0]["total"]')`` parses its source and raises
    ``SelectorError`` when the source does not follow the grammar. Attribute
    steps name public attributes, so they cannot start with ``_``. Item steps
    take a nonnegative integer up to 2**53 - 1 or a JSON string. A selector
    contains at most ``MAX_SELECTOR_BYTES`` UTF-8 bytes and
    ``MAX_SELECTOR_STEPS`` steps.
    """

    source: str
    root: str = field(init=False, repr=False, compare=False)
    path: tuple[SelectorStep, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        root, path = _parse(self.source)
        object.__setattr__(self, "root", root)
        object.__setattr__(self, "path", path)

    def resolve(self, namespace: Mapping[str, object]) -> object:
        """Return the selected value from a namespace such as notebook globals.

        Mapping keys take precedence over attributes. A step from ``None``
        selects ``None``, so ``peak.label`` reads as missing while ``peak`` is
        ``None``. Raises ``LookupError`` when the root is undefined or a step is
        unavailable.
        """

        if self.root not in namespace:
            raise LookupError(f"{self.root!r} is not defined")
        current = namespace[self.root]
        for kind, key in self.path:
            if current is None:
                return None
            if kind == "attribute" and isinstance(current, Mapping) and key in current:
                current = cast(Mapping[object, object], current)[key]
            elif kind == "attribute":
                try:
                    current = getattr(current, cast(str, key))
                except AttributeError as error:
                    raise LookupError(f"attribute {key!r} is unavailable") from error
            else:
                try:
                    current = cast(Any, current)[key]
                except (IndexError, KeyError, TypeError) as error:
                    raise LookupError(f"item {key!r} is unavailable") from error
        return current


def _parse(source: object) -> tuple[str, tuple[SelectorStep, ...]]:
    if not isinstance(source, str):
        raise TypeError("selector must be a string")
    if not source or source != source.strip():
        raise _selector_error(source, "must not be empty or contain surrounding whitespace")
    if len(_utf8(source, source)) > MAX_SELECTOR_BYTES:
        raise _selector_error(source, f"must contain at most {MAX_SELECTOR_BYTES} UTF-8 bytes")
    root = _IDENTIFIER.match(source)
    if root is None:
        raise _selector_error(source, "must start with an ASCII identifier")
    path: list[SelectorStep] = []
    position = root.end()
    while position < len(source):
        if len(path) == MAX_SELECTOR_STEPS:
            raise _selector_error(source, f"may contain at most {MAX_SELECTOR_STEPS} steps")
        if source[position] == ".":
            step, position = _parse_attribute(source, position)
        elif source[position] == "[":
            step, position = _parse_item(source, position)
        else:
            raise _selector_error(
                source, "may contain only ASCII identifiers, dot selection, and bracket indexing"
            )
        path.append(step)
    return root.group(), tuple(path)


def _parse_attribute(source: str, position: int) -> tuple[SelectorStep, int]:
    selected = _IDENTIFIER.match(source, position + 1)
    if selected is None:
        raise _selector_error(source, "dot selection requires an ASCII identifier")
    if selected.group().startswith("_"):
        raise _selector_error(source, "dot selection cannot name a private attribute")
    return SelectorStep("attribute", selected.group()), selected.end()


def _parse_item(source: str, position: int) -> tuple[SelectorStep, int]:
    position += 1
    selected_index = _INDEX.match(source, position)
    key: str | int
    if selected_index is not None:
        key = int(selected_index.group())
        if key > _MAX_INDEX:
            raise _selector_error(source, f"bracket indexes must be at most {_MAX_INDEX}")
        position = selected_index.end()
    elif source.startswith('"', position):
        try:
            key, consumed = _JSON_DECODER.raw_decode(source, position)
        except json.JSONDecodeError as error:
            raise _selector_error(source, "bracket keys must be JSON strings") from error
        _utf8(key, source)
        position = consumed
    else:
        raise _selector_error(source, "brackets require a nonnegative integer or JSON string")
    if not source.startswith("]", position):
        raise _selector_error(source, "bracket selection requires a closing ]")
    return SelectorStep("item", key), position + 1


def _utf8(text: str, source: str) -> bytes:
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as error:
        raise _selector_error(source, "must be well-formed Unicode") from error


def _selector_error(source: str, detail: str) -> SelectorError:
    return SelectorError(f"invalid value selector {source!r}: {detail}")


@dataclass(frozen=True, slots=True)
class Representation:
    """A value encoded in one media type. Text media types use UTF-8.

    ``width`` and ``height`` give a raster image's display size in CSS pixels.
    A matplotlib PNG displays at 100 CSS pixels per inch of figure size, as
    marimo shows figures, and a chart PNG at the chart's size. A PNG that
    ``represent()`` renders at ``scale`` 2 has twice as many pixels as its
    display size. A display method can report the size through IPython
    metadata. Otherwise both are ``None``.
    """

    media_type: str
    data: bytes = field(repr=False)
    width: int | None = None
    height: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.media_type, str) or not _MEDIA_TYPE.fullmatch(self.media_type):
            raise ValueError(f"{self.media_type!r} is not a lowercase type/subtype media type")
        if not isinstance(self.data, bytes):
            raise TypeError("representation data must be bytes")
        for size in (self.width, self.height):
            if size is not None and (type(size) is not int or size < 1):
                raise ValueError("representation width and height must be positive integers")


@dataclass(frozen=True, slots=True)
class Size:
    """A display size in points, 1/72 inch, such as a column's width.

    ``represent()`` draws a matplotlib figure or a Vega-Lite chart at this size,
    so its text keeps its point size where a document places it. Give a
    ``width``, a ``height``, or both. With one of them, a matplotlib figure keeps
    its aspect ratio and a chart keeps its own length in the other direction.
    Each length is a finite number from 1 to ``MAX_SIZE_POINTS`` (50 inches),
    which bounds the pixels of a PNG drawn at that size.
    """

    width: float | None = None
    height: float | None = None

    def __post_init__(self) -> None:
        if self.width is None and self.height is None:
            raise TypeError("size needs a width, a height, or both")
        for name in ("width", "height"):
            length = getattr(self, name)
            if length is None:
                continue
            if isinstance(length, bool) or not isinstance(length, (int, float)):
                raise TypeError(f"size {name} must be a number of points")
            if not math.isfinite(length) or not 1 <= length <= MAX_SIZE_POINTS:
                raise ValueError(f"size {name} must be from 1 to {MAX_SIZE_POINTS:,} points")


class RepresentationError(ValueError):
    """A value supports none of the accepted media types.

    ``reasons`` holds one sentence for each display method or conversion that
    failed, such as ``The item at /rows/0/total is infinite.`` The first
    failed conversion sets ``path``, the JSON Pointer of the failing item in
    the value, ``value_type``, its type as ``"module:QualName"``, and ``fix``,
    a rule or transform that converts it when one applies. ``accept`` repeats
    the accepted media types, and ``available`` lists media types the value
    offers.
    """

    def __init__(
        self,
        message: str,
        reasons: Iterable[str] = (),
        *,
        path: str = "",
        value_type: str | None = None,
        accept: Iterable[str] = (),
        available: Iterable[str] = (),
        fix: str | None = None,
    ) -> None:
        super().__init__(message)
        self.reasons = tuple(reasons)
        self.path = path
        self.value_type = value_type
        self.accept = tuple(accept)
        self.available = tuple(available)
        self.fix = fix


class RepresentationTooLarge(RepresentationError):
    """No accepted type answered, and one exceeded a size limit.

    ``represent()`` raises it when data holds more than ``MAX_JSON_VALUES``
    values for an accepted type and no later type answered. A host read
    raises it when every answering representation exceeds its byte limit.
    """


class RepresentationRenderError(RepresentationError):
    """A display method or renderer raised while representing a value.

    ``represent()`` raises it when no accepted type succeeded and at least one
    call raised. ``reasons`` names each call and its exception.
    """


class RepresentationRuleError(RepresentationError):
    """A caller rule raised, or a media rule returned something other than its media.

    ``represent()`` raises it as soon as the rule fails, before it tries a
    later accepted type. The message names the rule's source file and line,
    and ``path`` names the item the rule converted. A rule failure is a
    defect in the rules, so ``fix`` is ``None``.
    """


class RepresentationDependencyError(RepresentationError):
    """An accepted media type needs a package that is not installed.

    ``represent()`` raises it when no accepted type succeeded and one of them
    was out of reach because a renderer, such as vl-convert-python, is missing.
    """


class _JsonLimit(ValueError):
    pass


class _SourceError(ValueError):
    """Transform or rules source that cannot load, such as a syntax error."""


class _TransformFailed(ValueError):
    """A transform raised while converting a selected value."""


class _Unrepresentable(Exception):
    """A rule's value has no plain form. ``str(error)`` completes "the item at /x ..."."""


class _Unconverted(Exception):
    """A conversion failed at ``path`` in the value."""

    def __init__(self, reason: str, path: str, value_type: str, fix: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.path = path
        self.value_type = value_type
        self.fix = fix


class _RuleFailed(Exception):
    """A media rule raised or returned something other than its media, which fails the read."""

    def __init__(self, failure: _Unconverted) -> None:
        super().__init__(failure.reason)
        self.failure = failure


def normalize_accept(accept: Iterable[str]) -> tuple[str, ...]:
    """Return accepted media types in preference order, lowercased.

    Each entry is a ``type/subtype`` media type without parameters, or ``*/*``
    for the value's display form. An empty list also asks for the display
    form. Raises ``ValueError`` for a duplicate or invalid entry, or for more
    than ``MAX_ACCEPTED_MEDIA_TYPES`` entries.
    """

    if isinstance(accept, str):
        raise TypeError("accept must be a sequence of media types, not a string")
    accepted: list[str] = []
    for item in accept:
        if len(accepted) == MAX_ACCEPTED_MEDIA_TYPES:
            raise ValueError(f"accept may list at most {MAX_ACCEPTED_MEDIA_TYPES} media types")
        if not isinstance(item, str):
            raise TypeError("accepted media types must be strings")
        media_type = item.lower()
        if media_type != "*/*" and _MEDIA_TYPE.fullmatch(media_type) is None:
            raise ValueError(f"{item!r} is not a type/subtype media type")
        if media_type in accepted:
            raise ValueError(f"{item!r} appears more than once")
        accepted.append(media_type)
    return tuple(accepted)


def is_text(media_type: str) -> bool:
    """Return whether media of this type is UTF-8 text.

    ``text/*``, JSON and XML types with their ``+json`` and ``+xml``
    suffixes, ``application/javascript``, and marimo's error, mimebundle, and
    traceback types are text. Other types are bytes.
    """

    media_type = media_type.lower()
    kind, _, subtype = media_type.partition("/")
    return (
        kind == "text"
        or subtype.endswith(("+xml", "+json"))
        or subtype in {"json", "javascript", "xml"}
        or media_type
        in {
            "application/vnd.marimo+error",
            "application/vnd.marimo+mimebundle",
            "application/vnd.marimo+traceback",
        }
    )


def negotiate(accept: Iterable[str], offers: Sequence[str]) -> int | None:
    """Return the index of the offer that answers ``accept``, or ``None``.

    Each offer is the accept entry that produced an answer: a concrete media
    type for data, or ``*/*`` for the display form. ``accept`` lists entries
    in preference order, and an empty ``accept`` means ``*/*``. The first entry
    that equals an offer chooses the first such offer. A concrete type never
    matches a display answer, and ``*/*`` matches only a display answer.
    Entries compare case-insensitively. Type ranges such as ``image/*`` and
    parameters match nothing.
    """

    if isinstance(accept, str):
        raise TypeError("accept must be a sequence of media types, not a string")
    available = [offer.lower() for offer in offers]
    for entry in tuple(accept) or ("*/*",):
        if entry.lower() in available:
            return available.index(entry.lower())
    return None


def _is_json(media_type: str) -> bool:
    return media_type == "application/json" or media_type.endswith("+json")


_LANGUAGE = re.compile(r"[a-z][a-z0-9_+-]{0,31}")


def _identity(fields: Mapping[str, object]) -> str:
    text = json.dumps(fields, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _check_source(source: object, language: object, filename: object) -> None:
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source must be nonempty text")
    if not isinstance(language, str) or _LANGUAGE.fullmatch(language) is None:
        raise ValueError("language must be a lowercase language name such as 'python'")
    if not isinstance(filename, str) or not filename:
        raise TypeError("filename must be nonempty text")


@dataclass(frozen=True, slots=True)
class Transform:
    """Source that turns a selected value into the value a read represents.

    A Python transform runs in a fresh private module namespace on each read.
    With ``call``, the read applies the function of that name in the module
    to the value. Without ``call``, ``source`` is one expression that
    evaluates to a callable, such as ``"lambda rows: rows[:10]"``. A
    transform returns a value, never bytes. ``filename`` names the source in
    problems. ``sha256`` identifies the transform by its language, source,
    and call.
    """

    source: str
    call: str | None = None
    language: str = "python"
    filename: str = field(default="<transform>", compare=False, kw_only=True)

    def __post_init__(self) -> None:
        _check_source(self.source, self.language, self.filename)
        if self.call is not None and (
            not isinstance(self.call, str) or _IDENTIFIER.fullmatch(self.call) is None
        ):
            raise ValueError("call must name a function with an ASCII identifier")

    @classmethod
    def from_file(cls, path: str | os.PathLike[str], call: str | None = None) -> Transform:
        """Read a UTF-8 source file. ``call`` names its function, or the file is one expression."""

        file = pathlib.Path(path)
        return cls(file.read_text(encoding="utf-8"), call, filename=str(file))

    @property
    def sha256(self) -> str:
        """The SHA-256 of the canonical JSON of ``language``, ``source``, and ``call``."""

        return _identity({"call": self.call, "language": self.language, "source": self.source})


@dataclass(frozen=True, slots=True)
class Rules:
    """A source module whose ``register(rules)`` adds rules to a ``RuleSet``.

    A read loads the module in a fresh private namespace and passes it a
    ``RuleSet`` to register ``data`` and ``media`` rules. ``filename`` names
    the source in problems. ``sha256`` identifies the rules by their language
    and source.
    """

    source: str
    language: str = "python"
    filename: str = field(default="<rules>", compare=False, kw_only=True)

    def __post_init__(self) -> None:
        _check_source(self.source, self.language, self.filename)

    @classmethod
    def from_file(cls, path: str | os.PathLike[str]) -> Rules:
        """Read a UTF-8 rules module."""

        file = pathlib.Path(path)
        return cls(file.read_text(encoding="utf-8"), filename=str(file))

    @property
    def sha256(self) -> str:
        """The SHA-256 of the canonical JSON of ``language`` and ``source``."""

        return _identity({"language": self.language, "source": self.source})


@dataclass(frozen=True, slots=True)
class ReadSpec:
    """One request for one value.

    The read selects ``variable``, applies the optional JSON ``pointer``, then
    the optional ``transform``, and represents the result in the first media
    type of ``accept`` it supports. An empty ``accept`` or ``*/*`` asks for
    the value's display form. ``size`` draws a figure or chart at that size.
    """

    variable: str
    pointer: str = ""
    transform: Transform | None = None
    accept: tuple[str, ...] = ()
    size: Size | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.variable, str) or not self.variable:
            raise ValueError("A read needs a variable name.")
        if (
            not isinstance(self.pointer, str)
            or (self.pointer and not self.pointer.startswith("/"))
            or len(self.pointer.encode("utf-8")) > MAX_SELECTOR_BYTES
            or self.pointer.count("/") > MAX_SELECTOR_STEPS
            or re.search(r"~(?![01])", self.pointer)
        ):
            raise ValueError("A read needs a JSON Pointer with at most 64 tokens and 4096 bytes.")
        if self.transform is not None and not isinstance(self.transform, Transform):
            raise TypeError("transform must be a Transform.")
        if self.size is not None and not isinstance(self.size, Size):
            raise TypeError("size must be a Size.")
        object.__setattr__(self, "accept", normalize_accept(self.accept))


_Rule = Callable[[Any], object]
_LAZY_TYPE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*:[A-Za-z_][A-Za-z0-9_.]*")


def _rule_key(kind: object) -> type | str:
    if isinstance(kind, type):
        return kind
    if isinstance(kind, str) and _LAZY_TYPE.fullmatch(kind):
        return kind
    raise TypeError("a rule's type must be a class or a 'module:QualName' key")


def _type_name(kind: type) -> str:
    return f"{kind.__module__}:{kind.__qualname__}"


class RuleSet:
    """Rules that convert values by type, as a rules module's ``register(rules)`` adds them.

    ``data(type, fn)`` makes ``fn(value)`` return plain data for a value of
    ``type`` at any depth of a JSON or records conversion. ``media(type,
    media_type, fn)`` makes ``fn(value)`` return a root value of ``type`` as
    ``media_type``: bytes, plain data for a JSON type, or text for another
    text type. ``type`` is a class or a ``"module:QualName"`` key such as
    ``"polars:DataFrame"``, which matches once that module is in
    ``sys.modules`` and never imports it. A rule returns ``NotImplemented``
    to leave a value to the next matching rule.
    """

    __slots__ = ("_data", "_media", "_resolved")

    def __init__(self) -> None:
        self._data: dict[type | str, _Rule] = {}
        self._media: dict[str, dict[type | str, _Rule]] = {}
        self._resolved: dict[str, type] = {}

    def data(self, type: type | str, fn: _Rule) -> None:
        """Convert values of ``type`` to plain data with ``fn``."""

        if not callable(fn):
            raise TypeError("a data rule needs a callable")
        self._data[_rule_key(type)] = fn

    def media(self, type: type | str, media_type: str, fn: _Rule) -> None:
        """Represent a root value of ``type`` as ``media_type`` with ``fn``."""

        if not callable(fn):
            raise TypeError("a media rule needs a callable")
        accepted = normalize_accept((media_type,))
        if accepted == ("*/*",):
            raise ValueError("a media rule needs a concrete media type")
        self._media.setdefault(accepted[0], {})[_rule_key(type)] = fn

    def _resolve(self, key: str) -> type | None:
        resolved = self._resolved.get(key)
        if resolved is None:
            module, _, qualname = key.partition(":")
            found: object = sys.modules.get(module)
            for part in qualname.split("."):
                if found is None:
                    return None
                found = getattr(found, part, None)
            if isinstance(found, type):
                self._resolved[key] = resolved = found
        return resolved

    def _rule(self, rules: Mapping[type | str, _Rule], kind: type) -> _Rule | None:
        rule = rules.get(kind)
        if rule is not None:
            return rule
        for key, candidate in rules.items():
            if isinstance(key, str) and self._resolve(key) is kind:
                return candidate
        return None

    def _keys(self, kind: type) -> list[str]:
        return [
            media_type
            for media_type, rules in self._media.items()
            if any(self._rule(rules, base) is not None for base in kind.__mro__)
        ]


class _Session:
    """Caller rules, later sources first, then ``DEFAULT_RULES``.

    Each found rule comes with whether a caller registered it. A failing
    caller rule fails the read, and a failing default leaves its type
    unavailable as a failing renderer does.
    """

    def __init__(self, rules: Iterable[Rules | RuleSet]) -> None:
        if isinstance(rules, (str, Rules, RuleSet)):
            raise TypeError("rules must be a sequence of Rules or RuleSet values")
        caller: list[RuleSet] = []
        for item in rules:
            if isinstance(item, Rules):
                caller.append(_load_rules(item))
            elif isinstance(item, RuleSet):
                caller.append(item)
            else:
                raise TypeError("rules must be a sequence of Rules or RuleSet values")
        self._tiers = (tuple(reversed(caller)), (DEFAULT_RULES,))
        self._data: dict[tuple[type, bool], tuple[tuple[_Rule, bool], ...]] = {}

    def _found(
        self,
        kind: type,
        table: Callable[[RuleSet], Mapping[type | str, _Rule]],
        tiers: tuple[tuple[RuleSet, ...], ...] | None = None,
    ) -> list[tuple[_Rule, bool]]:
        found = []
        for tier in self._tiers if tiers is None else tiers:
            for base in kind.__mro__:
                for rules in tier:
                    rule = rules._rule(table(rules), base)
                    if rule is not None:
                        found.append((rule, rules is not DEFAULT_RULES))
        return found

    def data_rules(self, kind: type, *, defaults: bool = True) -> tuple[tuple[_Rule, bool], ...]:
        """Return the data rules for ``kind``: caller rules, then the defaults with ``defaults``."""

        rules = self._data.get((kind, defaults))
        if rules is None:
            tiers = self._tiers if defaults else self._tiers[:1]
            rules = tuple(self._found(kind, lambda rules: rules._data, tiers))
            self._data[(kind, defaults)] = rules
        return rules

    def media_rules(self, kind: type, media_type: str) -> list[tuple[_Rule, bool]]:
        return self._found(kind, lambda rules: rules._media.get(media_type, {}))

    def media_types(self, kind: type) -> list[str]:
        return [key for tier in self._tiers for rules in tier for key in rules._keys(kind)]


def _compile_source(source: Transform | Rules) -> Any:
    """Compile Python transform or rules source in the form a read runs it.

    A transform without ``call`` is one expression. Other sources are
    modules. Raises ``_SourceError`` naming the file and line of a syntax
    error.
    """

    label = "transform" if isinstance(source, Transform) else "rules"
    _runs_python(source.language, source.filename, label)
    expression = isinstance(source, Transform) and source.call is None
    try:
        if expression:
            return compile(source.source.strip(), source.filename, "eval")
        return compile(source.source, source.filename, "exec")
    except SyntaxError as error:
        if expression:
            raise _SourceError(
                f"The transform in {source.filename} is not one Python expression: "
                f"{error.msg} on line {error.lineno}."
            ) from None
        raise _SourceError(
            f"The {label} source {source.filename} has a syntax error on line "
            f"{error.lineno}: {error.msg}."
        ) from None


def _module(code: Any, filename: str, label: str) -> dict[str, Any]:
    namespace: dict[str, Any] = {"__name__": f"marimo_export_{label}"}
    try:
        exec(code, namespace)
    except Exception as error:
        raise _SourceError(
            f"Loading the {label} raised {type(error).__name__}: {error}{_where(error, filename)}."
        ) from None
    return namespace


def _where(error: BaseException, filename: str) -> str:
    line = None
    for frame in traceback.extract_tb(error.__traceback__):
        if frame.filename == filename:
            line = frame.lineno
    return f" ({filename}, line {line})" if line is not None else f" ({filename})"


def _runs_python(language: str, filename: str, label: str) -> None:
    if language != "python":
        raise _SourceError(
            f"The {label} in {filename} is {language}, and this runtime runs Python."
        )


def _load_rules(rules: Rules) -> RuleSet:
    register = _module(_compile_source(rules), rules.filename, "rules").get("register")
    if not callable(register):
        raise _SourceError(f"The rules in {rules.filename} define no register(rules) function.")
    loaded = RuleSet()
    try:
        register(loaded)
    except Exception as error:
        raise _SourceError(
            f"register(rules) raised {type(error).__name__}: {error}"
            f"{_where(error, rules.filename)}."
        ) from None
    return loaded


def _transformed(transform: Transform, value: object) -> object:
    """Apply ``transform`` to ``value`` in a fresh namespace."""

    code = _compile_source(transform)
    if transform.call is None:
        try:
            function = eval(code, {"__name__": "marimo_export_transform"})
        except Exception as error:
            raise _SourceError(
                f"The transform raised {type(error).__name__}: {error}"
                f"{_where(error, transform.filename)}."
            ) from None
    else:
        function = _module(code, transform.filename, "transform").get(transform.call)
    if not callable(function):
        target = transform.call or "expression"
        raise _SourceError(f"The transform {target} in {transform.filename} is not callable.")
    try:
        return function(value)
    except Exception as error:
        raise _TransformFailed(
            f"The transform raised {type(error).__name__}: {error}"
            f"{_where(error, transform.filename)}."
        ) from None


def represent(
    value: object,
    accept: Iterable[str],
    *,
    rules: Iterable[Rules | RuleSet] = (),
    scale: float = 2.0,
    size: Size | None = None,
) -> Representation:
    """Represent ``value`` in the first accepted media type it supports.

    A concrete media type asks for data. ``application/json`` converts the
    value with data rules, never with display methods. Records become an
    ``application/vnd.apache.arrow.stream`` table. Other types try media
    rules, then matplotlib and Vega-Lite renderers, then the value's
    ``_repr_mimebundle_()``, ``_repr_*_()``, or marimo ``_mime_()`` display
    methods. ``*/*``, and an empty ``accept``, return the value's display
    form, which falls back to ``text/plain`` text of ``repr(value)``.

    ``rules`` lists caller rules, ``Rules`` sources or in-process
    ``RuleSet``\\s, ahead of ``DEFAULT_RULES``. For a type, the rule for the
    nearest class in its method resolution order wins, a later source wins
    for the same class, and every caller rule wins over the defaults. Data
    rules apply to every value except ``None``, ``bool``, ``int``, ``float``,
    ``str``, ``dict``, ``list``, and ``tuple``.

    ``scale`` multiplies the pixel density of the PNG images this function
    renders and keeps their display size. The default matches marimo's
    double-density matplotlib rendering. ``size`` draws a copy of a figure or
    chart at that size and leaves ``value`` unchanged. Display methods ignore
    it.

    A media rule that raises, or returns neither its media nor
    ``NotImplemented``, fails the read. Data beyond ``MAX_JSON_VALUES`` for
    one accepted type leaves the next one.

    Raises ``RepresentationError`` naming each failure and a ``fix`` when the
    value supports none of the accepted types. The subclass
    ``RepresentationDependencyError`` means a missing renderer package left an
    accepted type out of reach, ``RepresentationRenderError`` means a display
    call or rule raised, and ``RepresentationTooLarge`` means data exceeded
    ``MAX_JSON_VALUES``.
    """

    accepted = normalize_accept(accept) or ("*/*",)
    scale = _scale(scale)
    if size is not None and not isinstance(size, Size):
        raise TypeError("size must be a Size")
    session = _Session(rules)
    calls = _Calls()
    concrete = tuple(media_type for media_type in accepted if media_type != "*/*")
    library = _library_source(value, scale, size, calls)
    display = (
        library,
        _bundle_source(value, concrete, calls),
        _method_source(value, calls),
        _mime_source(value, calls),
    )
    too_large = False
    for media_type in accepted:
        if media_type == "*/*":
            return _display(value, concrete, library, calls)
        try:
            representation = _by_media_rule(value, media_type, session, calls)
            if representation is None and media_type == "application/json":
                representation = _by_data(value, session, calls)
            elif representation is None:
                for source in display:
                    representation = source(media_type) if source is not None else None
                    if representation is not None:
                        break
                if representation is None and media_type == _ARROW:
                    representation = _by_records(value, session, calls)
        except _JsonLimit as error:
            too_large = True
            calls.note(f"As {media_type}, {error}")
            continue
        except _RuleFailed as error:
            raise _failure(value, accepted, session, calls, error) from None
        if representation is not None:
            return representation
    raise _failure(value, accepted, session, calls, too_large=too_large)


def _failure(
    value: object,
    accepted: tuple[str, ...],
    session: _Session,
    calls: _Calls,
    rule: _RuleFailed | None = None,
    *,
    too_large: bool = False,
) -> RepresentationError:
    name = _type_name(type(value))
    if rule is not None:
        calls.unconverted(rule.failure)
    detail = "".join(f" {reason}" for reason in calls.reasons)
    failure = (
        RepresentationRuleError
        if rule is not None
        else RepresentationTooLarge
        if too_large
        else RepresentationDependencyError
        if calls.dependency_missing
        else RepresentationRenderError
        if calls.raised
        else RepresentationError
    )
    first = rule.failure if rule is not None else calls.failure
    available = _available(value, session)
    fix = None if rule is not None else _refusal_fix(name, accepted, available, first, too_large)
    if fix is not None:
        detail += f" Fix: {fix}."
    return failure(
        f"{name} has no representation as {', '.join(accepted)}.{detail}",
        calls.reasons,
        path=first.path if first is not None else "",
        value_type=first.value_type if first is not None else name,
        accept=accepted,
        available=available,
        fix=fix,
    )


def _refusal_fix(
    name: str,
    accepted: tuple[str, ...],
    available: tuple[str, ...],
    first: _Unconverted | None,
    too_large: bool,
) -> str:
    """Name an accept entry the value answers, or else the rule or transform that converts it."""

    working = [t for t in available if t not in accepted and t != "*/*"]
    if too_large:
        narrower = "a pointer or a transform that filters or aggregates the value"
        return f'accept "{working[0]}", or {narrower}' if working else narrower
    if working:
        return f'accept "{working[0]}"'
    if first is not None and first.fix is not None:
        return first.fix
    wanted = next(media_type for media_type in accepted if media_type != "*/*")
    return f'rules.media("{name}", "{wanted}", lambda value: ...)'


def _available(value: object, session: _Session) -> tuple[str, ...]:
    """List the concrete types the value answers, then ``*/*``.

    Explicit JSON never consults display methods, so ``_repr_json_`` offers
    JSON only to the display form.
    """

    offered = session.media_types(type(value))
    if _matplotlib_figure(value) is not None or _is_vega_lite(value):
        offered.extend(("image/png", "image/svg+xml", "application/pdf"))
    offered.extend(
        media_type
        for media_type, method in _REPR_METHODS.items()
        if media_type != "application/json" and callable(getattr(type(value), method, None))
    )
    offered.append("*/*")
    return tuple(dict.fromkeys(offered))


def _scale(scale: object) -> float:
    if isinstance(scale, bool) or not isinstance(scale, (int, float)):
        raise TypeError("scale must be a number")
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("scale must be a positive finite number")
    return float(scale)


_Result = TypeVar("_Result")
_Source = Callable[[str], "Representation | None"]


class _Calls:
    """Run each display call once and keep the reasons calls failed."""

    def __init__(self) -> None:
        self.reasons: list[str] = []
        self.dependency_missing = False
        self.raised = False
        self.failure: _Unconverted | None = None
        self._results: dict[str, object] = {}

    def __call__(self, label: str, call: Callable[[], _Result]) -> _Result | None:
        if label not in self._results:
            try:
                self._results[label] = call()
            except Exception as error:
                self._results[label] = None
                self.raised = True
                self.dependency_missing |= isinstance(error, ImportError)
                self.note(f"{label} raised {type(error).__name__}: {error}")
        return cast("_Result | None", self._results[label])

    def note(self, reason: str) -> None:
        reason = reason if reason.endswith(".") else f"{reason}."
        if reason not in self.reasons:
            self.reasons.append(reason)

    def unconverted(self, failure: _Unconverted) -> None:
        if self.failure is None:
            self.failure = failure
        self.note(f"{failure.reason[:1].upper()}{failure.reason[1:]}")


def _displayed(media_type: str, data: object, metadata: object) -> Representation | None:
    payload = _payload(media_type, data)
    if payload is None:
        return None
    size = metadata if isinstance(metadata, Mapping) else {}
    width, height = _dimension(size.get("width")), _dimension(size.get("height"))
    pixels = _png_dimensions(media_type, payload)
    if pixels is not None:
        if width is not None and height is None:
            height = max(1, round(width * pixels[1] / pixels[0]))
        elif height is not None and width is None:
            width = max(1, round(height * pixels[0] / pixels[1]))
    return Representation(media_type, payload, width, height)


def _png_dimensions(media_type: str, data: bytes) -> tuple[int, int] | None:
    if (
        media_type != "image/png"
        or len(data) < 24
        or data[:8] != _PNG_SIGNATURE
        or data[12:16] != b"IHDR"
    ):
        return None
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    return (width, height) if width and height else None


def _rendered(media_type: str, data: bytes, density: float) -> Representation:
    """Return rendered bytes with a PNG's display size, its pixels over ``density``."""

    pixels = _png_dimensions(media_type, data)
    if pixels is None:
        return Representation(media_type, data)
    return Representation(
        media_type, data, _dimension(pixels[0] / density), _dimension(pixels[1] / density)
    )


def _dimension(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return round(value) if math.isfinite(value) and value >= 1 else None


def _split(result: object) -> tuple[object, object]:
    """Separate IPython display data from the metadata it may return with it."""

    if isinstance(result, tuple) and len(result) == 2:
        return result[0], result[1]
    return result, None


def _payload(media_type: str, data: object) -> bytes | None:
    """Return display data as bytes. Binary data may arrive as base64 text."""

    if isinstance(data, (bytes, bytearray, memoryview)):
        return bytes(data) or None
    if media_type.endswith("json") and isinstance(data, (dict, list, bool, int, float)):
        # IPython display data for a JSON media type is the decoded value. A
        # string stays JSON text, as in marimo's ``_mime_()``.
        try:
            text = json.dumps(data, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            return None
        return text.encode("utf-8")
    if not isinstance(data, str) or not data:
        return None
    data_url = f"data:{media_type};base64,"
    if data[: len(data_url)].lower() == data_url:
        return _base64(data[len(data_url) :])
    if is_text(media_type):
        return data.encode("utf-8")
    return _base64(data)


def _base64(text: str) -> bytes | None:
    try:
        return base64.b64decode("".join(text.split()), validate=True) or None
    except (binascii.Error, ValueError):
        return None


def _bundle(
    value: object, concrete: tuple[str, ...], calls: _Calls
) -> tuple[Mapping[str, object], Mapping[str, object]] | None:
    method = getattr(type(value), "_repr_mimebundle_", None)
    if not callable(method):
        return None

    # IPython passes include and exclude, and marimo calls the method without
    # arguments. Pass them when the signature takes them or cannot be read.
    arguments: dict[str, object] = {"include": list(concrete), "exclude": []} if concrete else {}
    try:
        inspect.signature(method).bind(value, **arguments)
    except TypeError:
        arguments = {}
    except ValueError:
        pass
    result = calls("_repr_mimebundle_()", lambda: method(value, **arguments))  # pyrefly: ignore[not-callable]
    bundle, metadata = _split(result)
    if not isinstance(bundle, Mapping):
        return None
    sizes = cast(Mapping[str, object], metadata) if isinstance(metadata, Mapping) else {}
    return cast(Mapping[str, object], bundle), sizes


def _bundle_source(value: object, concrete: tuple[str, ...], calls: _Calls) -> _Source | None:
    if not callable(getattr(type(value), "_repr_mimebundle_", None)):
        return None

    def source(media_type: str) -> Representation | None:
        found = _bundle(value, concrete, calls)
        if found is None:
            return None
        bundle, sizes = found
        return _displayed(media_type, bundle.get(media_type), sizes.get(media_type))

    return source


_REPR_METHODS = {
    "application/json": "_repr_json_",
    "application/pdf": "_repr_pdf_",
    "image/jpeg": "_repr_jpeg_",
    "image/png": "_repr_png_",
    "image/svg+xml": "_repr_svg_",
    "text/html": "_repr_html_",
    "text/latex": "_repr_latex_",
    "text/markdown": "_repr_markdown_",
}


def _method_source(value: object, calls: _Calls) -> _Source:
    def source(media_type: str) -> Representation | None:
        name = _REPR_METHODS.get(media_type)
        method = getattr(type(value), name, None) if name is not None else None
        if not callable(method):
            return None
        data, metadata = _split(calls(f"{name}()", lambda: method(value)))
        return _displayed(media_type, data, metadata)

    return source


def _mime_source(value: object, calls: _Calls) -> _Source | None:
    method = getattr(type(value), "_mime_", None)
    if not callable(method):
        return None

    def source(media_type: str) -> Representation | None:
        result = calls("_mime_()", lambda: method(value))  # pyrefly: ignore[not-callable]
        if not isinstance(result, (tuple, list)) or len(result) != 2:
            return None
        mimetype, data = result
        if not isinstance(mimetype, str) or mimetype.lower() != media_type:
            return None
        return _displayed(media_type, data, None)

    return source


_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_MATPLOTLIB_FORMATS = {
    "application/pdf": "pdf",
    "image/png": "png",
    "image/svg+xml": "svg",
}
# Omit the dates matplotlib writes by default, and salt SVG element IDs with a
# constant, so equal figures produce equal bytes. PDF embeds TrueType fonts,
# which print preflight checks accept and matplotlib's default Type 3 fonts fail.
_MATPLOTLIB_METADATA: dict[str, dict[str, None]] = {
    "pdf": {"CreationDate": None},
    "svg": {"Date": None},
}
_MATPLOTLIB_SETTINGS: dict[str, dict[str, object]] = {
    "pdf": {"pdf.fonttype": 42},
    "svg": {"svg.hashsalt": "marimo-export"},
}
_VEGA_LITE_SCHEMA = re.compile(
    r"https://vega\.github\.io/schema/vega-lite/v(?P<major>[1-9][0-9]*)"
    r"(?:\.[0-9]+)*\.json(?:[?#].*)?"
)


def _library_source(
    value: object, scale: float, size: Size | None, calls: _Calls
) -> _Source | None:
    figure = _matplotlib_figure(value)
    if figure is not None:
        return lambda media_type: _matplotlib(figure, media_type, scale, size, calls)
    if _is_vega_lite(value):
        return lambda media_type: _vega_lite(value, media_type, scale, size, calls)
    return None


def _matplotlib_figure(value: object) -> Any:
    module = sys.modules.get("matplotlib.figure")
    artist = sys.modules.get("matplotlib.artist")
    if module is None or artist is None or not isinstance(value, (module.Figure, artist.Artist)):
        return None
    figure: Any = value
    while not isinstance(figure, module.Figure):
        figure = getattr(figure, "figure", None)
        if figure is None or figure is value:
            return None
    return figure


def _matplotlib(
    figure: Any, media_type: str, scale: float, size: Size | None, calls: _Calls
) -> Representation | None:
    format = _MATPLOTLIB_FORMATS.get(media_type)
    if format is None:
        return None
    data = calls(f"savefig(format={format!r})", lambda: _savefig(figure, format, scale, size))
    # marimo displays a figure at 100 CSS pixels per inch whatever its DPI.
    return _rendered(media_type, data, figure.dpi * scale / 100) if data else None


def _savefig(figure: Any, format: str, scale: float, size: Size | None) -> bytes:
    buffer = io.BytesIO()
    matplotlib = sys.modules["matplotlib"]
    sized = _resized(figure, size) if size is not None else None
    try:
        drawn = figure if sized is None else sized
        with matplotlib.rc_context(_MATPLOTLIB_SETTINGS.get(format, {})), warnings.catch_warnings():
            # A sized copy that tight layout cannot fully arrange, such as one
            # with manually placed axes, keeps its own layout.
            warnings.filterwarnings("ignore", "This figure includes Axes that are not compatible")
            drawn.savefig(
                buffer,
                format=format,
                dpi=figure.dpi * scale,
                # A sized copy fits its text inside the requested canvas, so
                # its page keeps that size.
                bbox_inches=None if sized is not None else "tight",
                metadata=_MATPLOTLIB_METADATA.get(format),
            )
    finally:
        pyplot = sys.modules.get("matplotlib.pyplot")
        if sized is not None and pyplot is not None:
            # Copying a pyplot figure registers the copy with pyplot.
            pyplot.close(sized)
    return buffer.getvalue()


def _resized(figure: Any, size: Size) -> Any | None:
    """Return a copy of ``figure`` at ``size``, with fonts at their point sizes.

    The copy fits its labels inside the new size with its own layout engine,
    or with matplotlib's tight layout when it has none, and without padding,
    so its ink lines up with the text beside it on the page. Returns ``None``
    when Python cannot copy the figure, such as in a Pyodide runtime whose
    figures hold uncopyable counters, and the figure then draws at its own
    size.
    """

    width, height = figure.get_size_inches()
    try:
        sized = copy.deepcopy(figure)
    except (TypeError, copy.Error, RecursionError):
        return None
    engine = sized.get_layout_engine()
    if engine is None:
        sized.set_layout_engine("tight", pad=0)
    elif type(engine).__name__ == "ConstrainedLayoutEngine":
        engine.set(w_pad=0, h_pad=0)
    if size.width is None:
        tall = cast(float, size.height) / 72
        sized.set_size_inches(tall * width / height, tall)
    else:
        wide = size.width / 72
        sized.set_size_inches(
            wide, size.height / 72 if size.height is not None else wide * height / width
        )
    return sized


def _is_vega_lite(value: object) -> bool:
    """Return whether ``value`` is an Altair chart or a Vega-Lite specification."""

    altair = sys.modules.get("altair")
    if altair is not None and isinstance(value, altair.TopLevelMixin):
        return True
    schema = (
        cast(Mapping[str, object], value).get("$schema") if isinstance(value, Mapping) else None
    )
    return isinstance(schema, str) and _VEGA_LITE_SCHEMA.fullmatch(schema) is not None


def _vega_lite(
    value: object, media_type: str, scale: float, size: Size | None, calls: _Calls
) -> Representation | None:
    if media_type not in {"application/pdf", "image/png", "image/svg+xml"}:
        return None
    try:
        import vl_convert
    except ImportError:
        calls.note("Vega-Lite charts need vl-convert-python for PDF, SVG, and PNG output")
        calls.dependency_missing = True
        return None
    specification = calls("Vega-Lite specification", lambda: _vega_lite_specification(value))
    if specification is None:
        return None
    if size is not None:
        specification = _sized_vega_lite(specification, size)
    if media_type == "application/pdf":
        pdf = calls("vl-convert PDF", lambda: vl_convert.vegalite_to_pdf(specification))
        return Representation(media_type, pdf) if pdf else None
    if media_type == "image/svg+xml":
        svg = calls("vl-convert SVG", lambda: vl_convert.vegalite_to_svg(specification))
        return Representation(media_type, svg.encode("utf-8")) if svg else None
    png = calls("vl-convert PNG", lambda: vl_convert.vegalite_to_png(specification, scale=scale))
    return _rendered(media_type, png, scale) if png else None


def _vega_lite_specification(value: object) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(cast(Mapping[str, Any], value))
    # Inline every row under Altair's default transformer, so the specification
    # renders without the notebook's data files or row limit. The transformer
    # registry is process-wide state.
    with sys.modules["altair"].data_transformers.enable("default", max_rows=None):
        return cast(Any, value).to_dict()


# Compound charts size each of their views, so a size applies to single and
# layered views.
_VEGA_LITE_COMPOUND = frozenset({"concat", "facet", "hconcat", "repeat", "vconcat"})


def _sized_vega_lite(specification: dict[str, Any], size: Size) -> dict[str, Any]:
    if not _VEGA_LITE_COMPOUND.isdisjoint(specification):
        return specification
    # vl-convert draws one Vega-Lite pixel as one point, and "fit" sizes the
    # whole chart, with its axes and legends, to the given lengths.
    sized = {**specification, "autosize": {"type": "fit", "contains": "padding"}}
    if size.width is not None:
        sized["width"] = size.width
    if size.height is not None:
        sized["height"] = size.height
    return sized


_ARROW = "application/vnd.apache.arrow.stream"
_NPY = "application/x-npy"
_DISPLAY_ORDER = (
    "text/html",
    "text/markdown",
    "image/svg+xml",
    "image/png",
    "image/jpeg",
    "text/latex",
    "application/json",
    "application/pdf",
)


def _display(
    value: object, concrete: tuple[str, ...], library: _Source | None, calls: _Calls
) -> Representation:
    """Return the value's display form, as a notebook would show it."""

    if library is not None and _matplotlib_figure(value) is not None:
        figure = library("image/png")
        if figure is not None:
            return figure
    method = getattr(type(value), "_mime_", None)
    if callable(method):
        result = calls("_mime_()", lambda: method(value))  # pyrefly: ignore[not-callable]
        if isinstance(result, (tuple, list)) and len(result) == 2 and isinstance(result[0], str):
            media_type = result[0].lower()
            if _MEDIA_TYPE.fullmatch(media_type):
                shown = _displayed(media_type, result[1], None)
                if shown is not None:
                    return shown
    found = _bundle(value, concrete, calls)
    if found is not None:
        bundle, sizes = found
        ranked = [t for t in _DISPLAY_ORDER if t in bundle]
        ranked += [t for t in bundle if isinstance(t, str) and t not in ranked]
        for media_type in ranked:
            if media_type != "text/plain" and _MEDIA_TYPE.fullmatch(media_type):
                shown = _displayed(media_type, bundle[media_type], sizes.get(media_type))
                if shown is not None:
                    return shown
    methods = _method_source(value, calls)
    for media_type in _DISPLAY_ORDER:
        shown = methods(media_type)
        if shown is not None:
            return shown
    return Representation("text/plain", repr(value).encode("utf-8", "backslashreplace"))


def _by_media_rule(
    value: object, media_type: str, session: _Session, calls: _Calls
) -> Representation | None:
    """Represent a root value with the first media rule that does not return ``NotImplemented``.

    A caller rule that raises, or any rule that returns neither its media nor
    ``NotImplemented``, fails the read. A default rule that raises leaves the
    type unavailable, as a failing renderer does.
    """

    name = _type_name(type(value))
    for rule, caller in session.media_rules(type(value), media_type):
        label = f"The {media_type} rule for {name}"
        try:
            result = rule(value)
        except _JsonLimit:
            raise
        except Exception as error:
            reason = f"{label} raised {type(error).__name__}: {error}"
            if caller:
                raise _RuleFailed(
                    _Unconverted(f"{reason}{_rule_where(rule, error)}", "", name)
                ) from None
            calls.raised = True
            calls.dependency_missing |= isinstance(error, ImportError)
            calls.note(reason)
            return None
        if result is NotImplemented:
            continue
        if isinstance(result, (bytes, bytearray, memoryview)):
            return Representation(media_type, bytes(result))
        if _is_json(media_type):
            try:
                return Representation(media_type, _json_bytes(result, session))
            except _Unconverted as failure:
                raise _RuleFailed(
                    _Unconverted(
                        f"{label} returned data where {failure.reason}",
                        failure.path,
                        failure.value_type,
                        failure.fix,
                    )
                ) from None
        if isinstance(result, str) and is_text(media_type):
            return Representation(media_type, result.encode("utf-8"))
        raise _RuleFailed(
            _Unconverted(
                f"{label} returned a {_type_name(type(result))}, which is not "
                f"{'text or bytes' if is_text(media_type) else 'bytes'}",
                "",
                name,
            )
        )
    return None


def _rule_where(rule: _Rule, error: BaseException) -> str:
    code = getattr(rule, "__code__", None)
    return "" if code is None else _where(error, code.co_filename)


def _by_data(value: object, session: _Session, calls: _Calls) -> Representation | None:
    try:
        return Representation("application/json", _json_bytes(value, session))
    except _Unconverted as failure:
        calls.unconverted(failure)
        return None


def _json_bytes(value: object, session: _Session) -> bytes:
    data = _Walk(session).plain(value)
    return json.dumps(data, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def _part(path: str) -> str:
    return f"the item at {path}" if path else "the value"


def _pointer(path: str, key: str | int) -> str:
    if isinstance(key, int):
        return f"{path}/{key}"
    return f"{path}/{key.replace('~', '~0').replace('/', '~1')}"


_NO_RULE = object()
_SCALARS = frozenset({bool, int, float, str})
_CONTAINERS = frozenset({dict, list, tuple})
# Arrow has columns for these types, so records keep them unless a caller rule converts them.
_ARROW_SCALARS = (
    datetime.date,
    datetime.time,
    datetime.timedelta,
    decimal.Decimal,
    bytes,
    bytearray,
    memoryview,
)


class _Members(tuple):
    """A set's members, which the walk sorts once it has converted them."""

    __slots__ = ()


def _members(value: Iterable[object]) -> _Members:
    return _Members(value)


def _order(item: object) -> tuple[Any, ...]:
    """Order converted set members: null, booleans, numbers by value, text, arrays, objects.

    Text compares by Unicode code point, arrays element by element, and
    objects by their canonical JSON. Numbers of equal value order by their
    JSON text. Values that only records keep, such as dates, follow by type
    name and text.
    """

    if item is None:
        return (0,)
    if isinstance(item, bool):
        return (1, item)
    if isinstance(item, (int, float)):
        return (2, item, repr(item))
    if isinstance(item, str):
        return (3, item)
    if isinstance(item, list):
        return (4, tuple(_order(member) for member in item))
    if isinstance(item, dict):
        return (5, _canonical(item))
    return (6, _type_name(type(item)), str(item))


class _Walk:
    """Convert a value to plain data with the session's data rules at every depth.

    Dates and times become ISO 8601 text, durations become seconds, NaN
    becomes null, sets become sorted lists, and tables become lists of row
    objects. With ``records``, dates, times, durations, decimals, and bytes
    stay Python values for an Arrow table unless a caller rule converts them.
    Each value and each object key counts toward ``MAX_JSON_VALUES``, as in
    portable JSON.
    """

    def __init__(self, session: _Session, *, records: bool = False) -> None:
        self.session = session
        self.records = records
        self.count = 0
        self.active: dict[int, str] = {}

    def plain(self, value: object, path: str = "", depth: int = 0) -> object:
        held: list[object] = []
        try:
            while True:
                if depth > _MAX_JSON_DEPTH:
                    raise _Unconverted(
                        f"{_part(path)} nests deeper than {_MAX_JSON_DEPTH} levels",
                        path,
                        _type_name(type(value)),
                    )
                kind = type(value)
                if value is None or kind in _SCALARS:
                    self.counted(1)
                    return self.scalar(value, path)
                identity = id(value)
                if identity in self.active:
                    raise _Unconverted(
                        f"{_part(path)} refers back to {_part(self.active[identity])}",
                        path,
                        _type_name(kind),
                        "a transform that breaks the reference cycle",
                    )
                self.active[identity] = path
                held.append(value)
                native = self.records and isinstance(value, _ARROW_SCALARS)
                if kind not in _CONTAINERS and kind is not _Members:
                    converted = self.converted(value, path, defaults=not native)
                    if converted is not _NO_RULE:
                        value = converted
                        depth += 1
                        continue
                self.counted(1)
                if native:
                    return _arrow_scalar(value, path)
                return self.structure(value, path, depth)
        finally:
            for item in held:
                del self.active[id(item)]

    def counted(self, values: int) -> None:
        self.count += values
        if self.count > MAX_JSON_VALUES:
            raise _JsonLimit(
                f"the value holds more than {MAX_JSON_VALUES:,} JSON values, "
                "so filter or aggregate it"
            )

    def converted(self, value: object, path: str, *, defaults: bool = True) -> object:
        kind = type(value)
        name = _type_name(kind)
        for rule, caller in self.session.data_rules(kind, defaults=defaults):
            try:
                result = rule(value)
            except (_JsonLimit, _Unconverted, _RuleFailed):
                raise
            except _Unrepresentable as error:
                raise _Unconverted(f"{_part(path)} {error}", path, name) from None
            except Exception as error:
                reason = (
                    f"the data rule for {_part(path)}, a {name}, raised "
                    f"{type(error).__name__}: {error}"
                )
                if caller:
                    raise _RuleFailed(
                        _Unconverted(f"{reason}{_rule_where(rule, error)}", path, name)
                    ) from None
                raise _Unconverted(
                    reason, path, name, f'rules.data("{name}", lambda value: ...)'
                ) from None
            if result is not NotImplemented:
                return result
        return _NO_RULE

    @staticmethod
    def scalar(value: object, path: str) -> object:
        if isinstance(value, float):
            if math.isnan(value):
                return None
            if math.isinf(value):
                raise _Unconverted(f"{_part(path)} is infinite", path, "builtins:float")
        return value

    def structure(self, value: object, path: str, depth: int) -> object:
        if isinstance(value, Mapping):
            items: dict[str, object] = {}
            for key, item in cast(Mapping[object, object], value).items():
                if not isinstance(key, str):
                    raise _Unconverted(
                        f"{_part(path)} has a key that is not text: {key!r}",
                        path,
                        _type_name(type(value)),
                    )
                self.counted(1)
                items[key] = self.plain(item, _pointer(path, key), depth + 1)
            return items
        if isinstance(value, (list, tuple)):
            converted = [
                self.plain(item, _pointer(path, index), depth + 1)
                for index, item in enumerate(cast(Sequence[object], value))
            ]
            if isinstance(value, _Members):
                # Members with equal order keys, such as records with the same
                # items in another key order, sort by their own bytes, so set
                # iteration order never reaches the output.
                converted.sort(key=lambda item: (_order(item), _emitted(item)))
            return converted
        if isinstance(value, (bool, int, float, str)):
            return self.scalar(value, path)
        name = _type_name(type(value))
        raise _Unconverted(
            f"{_part(path)} is a {name} with no data rule", path, name, _data_fix(value, name)
        )


def _arrow_scalar(value: object, path: str) -> object:
    if type(value).__name__ == "NaTType":
        return None
    if isinstance(value, (bytearray, memoryview)):
        return bytes(value)
    if isinstance(value, datetime.datetime) and value.tzinfo is not None:
        return value.astimezone(datetime.timezone.utc)
    if isinstance(value, decimal.Decimal) and not value.is_finite():
        raise _Unconverted(
            f"{_part(path)} is {value}, which an Arrow decimal cannot hold",
            path,
            "decimal:Decimal",
            "a transform that replaces it with None",
        )
    return value


def _data_fix(value: object, name: str) -> str:
    names: list[str] = []
    for kind in type(value).__mro__:
        slots = kind.__dict__.get("__slots__", ())
        names.extend([slots] if isinstance(slots, str) else slots)
    names.extend(getattr(value, "__dict__", {}))
    public = [n for n in dict.fromkeys(names) if isinstance(n, str) and n.isidentifier()]
    public = [n for n in public if not n.startswith("_")][:8]
    body = ", ".join(f'"{n}": value.{n}' for n in public) if public else "..."
    return f'rules.data("{name}", lambda value: {{{body}}})'


def _by_records(value: object, session: _Session, calls: _Calls) -> Representation | None:
    try:
        rows = _Walk(session, records=True).plain(value)
        if not isinstance(rows, list):
            name = _type_name(type(value))
            fix = (
                "a transform such as lambda columns: "
                "[dict(zip(columns, row)) for row in zip(*columns.values())]"
                if isinstance(rows, dict)
                else "a transform that returns a list of records"
            )
            raise _Unconverted(
                f"the value is a {name}, and an Arrow table needs a list of records",
                "",
                name,
                fix,
            )
        _check_records(rows)
    except _Unconverted as failure:
        calls.unconverted(failure)
        return None
    data = calls("Arrow records", lambda: _records_arrow(rows))
    return None if data is None else Representation(_ARROW, data)


def _shape(value: object, where: str) -> object:
    """Return the Arrow column kind of a records value: a name, a record of kinds, or a list."""

    if value is None:
        return None
    if isinstance(value, dict):
        return {key: _shape(item, _pointer(where, key)) for key, item in value.items()}
    if isinstance(value, list):
        shape = None
        for index, item in enumerate(value):
            place = _pointer(where, index)
            shape = _unified(shape, _shape(item, place), place)
        return [shape]
    if isinstance(value, bool):
        return "a boolean"
    if isinstance(value, (int, float)):
        return "a number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, datetime.datetime):
        return "a datetime" if value.tzinfo is None else "a datetime with a time zone"
    if isinstance(value, datetime.date):
        return "a date"
    if isinstance(value, datetime.time):
        return "a time"
    if isinstance(value, datetime.timedelta):
        return "a duration"
    return "a decimal" if isinstance(value, decimal.Decimal) else "bytes"


def _label(shape: object) -> str:
    return (
        "a record"
        if isinstance(shape, dict)
        else "a list"
        if isinstance(shape, list)
        else (str(shape))
    )


class _Disagree(Exception):
    def __init__(self, where: str, detail: str) -> None:
        super().__init__(detail)
        self.where = where


def _unified(first: object, second: object, where: str) -> object:
    if first is None:
        return second
    if second is None:
        return first
    if isinstance(first, dict) and isinstance(second, dict):
        for key in first:
            if key not in second:
                raise _Disagree(_pointer(where, key), "has no {key}, which earlier rows have")
        for key in second:
            if key not in first:
                raise _Disagree(_pointer(where, key), "has {key}, which earlier rows lack")
        return {key: _unified(first[key], second[key], _pointer(where, key)) for key in first}
    if isinstance(first, list) and isinstance(second, list):
        return [_unified(first[0], second[0], where)]
    if first != second:
        raise _Disagree(
            where, f"holds {_label(second)} at {{key}} where earlier rows hold {_label(first)}"
        )
    return first


def _check_records(rows: list[object]) -> None:
    """Check that every row is a record with the keys and kinds of the rows before it."""

    schema: object = None
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise _Unconverted(
                f"row {index} is {_label(_shape(row, ''))}, and an Arrow table needs records",
                f"/{index}",
                _type_name(type(row)),
                "a transform that returns a list of records",
            )
        try:
            shape = _shape(row, "")
            schema = _unified(schema, shape, "") if index else shape
        except _Disagree as error:
            key = f'"{error.where[1:]}"' if error.where else "the row"
            raise _Unconverted(
                f"row {index} {str(error).format(key=key)}",
                f"/{index}{error.where}",
                "builtins:dict",
                f"a transform that gives every row the same kind of value at {key}",
            ) from None
    _check_columns_fit(rows)


_ARROW_DECIMAL_DIGITS = 38


def _check_columns_fit(rows: list[object]) -> None:
    """Refuse a value its Arrow column cannot hold, naming the row and key.

    Both Arrow writers would otherwise differ: one raises and the other
    writes null or widens the column. A decimal column takes the largest
    scale of its values, so each value needs its whole digits plus that
    scale within 38 digits.
    """

    decimals: dict[tuple[str | None, ...], list[tuple[str, decimal.Decimal, int, int]]] = {}

    def refuse(where: str, held: str, why: str, fix: str) -> _Unconverted:
        _, row, key = where.split("/", 2)
        return _Unconverted(
            f'row {row} holds {held} at "{key}", {why}', where, "builtins:dict", fix
        )

    def visit(value: object, column: tuple[str | None, ...], where: str) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                visit(item, (*column, key), _pointer(where, key))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                visit(item, (*column, None), _pointer(where, index))
        elif isinstance(value, int) and not isinstance(value, bool):
            if not -(2**63) <= value < 2**63:
                raise refuse(
                    where,
                    str(value),
                    "beyond a 64-bit integer",
                    "a transform that converts it to text or a float",
                )
        elif isinstance(value, datetime.time) and value.tzinfo is not None:
            raise refuse(
                where,
                "a time with a zone",
                "which an Arrow time cannot keep",
                "a transform that drops the zone or combines the time with a date",
            )
        elif isinstance(value, decimal.Decimal):
            _, digits, exponent = value.as_tuple()
            scale = max(0, -cast(int, exponent))
            whole = max(0, len(digits) + cast(int, exponent))
            decimals.setdefault(column, []).append((where, value, whole, scale))

    for index, row in enumerate(rows):
        visit(row, (), f"/{index}")
    for found in decimals.values():
        scale = max(item[3] for item in found)
        for where, value, whole, _ in found:
            if whole + scale > _ARROW_DECIMAL_DIGITS:
                raise refuse(
                    where,
                    str(value),
                    f"which needs {whole + scale} digits at the column's scale of {scale}, "
                    f"beyond an Arrow decimal's {_ARROW_DECIMAL_DIGITS}",
                    "a transform that rounds the column or converts it to float",
                )


def _records_arrow(rows: list[object]) -> bytes:
    polars = sys.modules.get("polars")
    if polars is not None:
        frame = polars.from_dicts(rows, infer_schema_length=None) if rows else polars.DataFrame()
        return _polars_arrow(frame)
    try:
        import pyarrow
    except ImportError:
        raise ImportError("An Arrow table of records needs Polars or PyArrow.") from None
    table = pyarrow.Table.from_pylist(cast(list[dict[str, Any]], rows))
    return _pyarrow_stream(table.cast(pyarrow.schema([_polars_field(f) for f in table.schema])))


def _polars_field(field: Any) -> Any:
    """Return a PyArrow records field with the type Polars writes for it.

    Records become the same Arrow schema whichever library the runtime
    loaded. Polars writes 64-bit offsets, nanosecond times, and decimals
    with a precision of 38.
    """

    pyarrow = sys.modules["pyarrow"]
    kind = field.type
    if pyarrow.types.is_decimal(kind):
        kind = pyarrow.decimal128(_ARROW_DECIMAL_DIGITS, kind.scale)
    elif pyarrow.types.is_string(kind):
        kind = pyarrow.large_string()
    elif pyarrow.types.is_binary(kind):
        kind = pyarrow.large_binary()
    elif pyarrow.types.is_time(kind):
        kind = pyarrow.time64("ns")
    elif pyarrow.types.is_struct(kind):
        kind = pyarrow.struct([_polars_field(kind.field(i)) for i in range(kind.num_fields)])
    elif pyarrow.types.is_list(kind) or pyarrow.types.is_large_list(kind):
        kind = pyarrow.large_list(_polars_field(kind.value_field))
    return field.with_type(kind)


def _polars_arrow(frame: Any) -> bytes:
    sink = io.BytesIO()
    # The oldest compatibility level writes standard string, binary, and list
    # columns, which every Arrow reader decodes, in place of view types.
    compat = sys.modules["polars"].CompatLevel.oldest()
    frame.write_ipc_stream(sink, compression="uncompressed", compat_level=compat)
    return sink.getvalue()


def _pyarrow_stream(table: Any) -> bytes:
    pyarrow = sys.modules["pyarrow"]
    sink = io.BytesIO()
    with pyarrow.ipc.new_stream(sink, table.schema) as writer:
        writer.write(table)
    return sink.getvalue()


def _pandas_arrow(frame: Any) -> bytes:
    import pyarrow

    return _pyarrow_stream(pyarrow.Table.from_pandas(frame))


def _npy(array: Any) -> bytes:
    sink = io.BytesIO()
    sys.modules["numpy"].save(sink, array, allow_pickle=False)
    return sink.getvalue()


def _canonical(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _emitted(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _iso(value: datetime.date | datetime.time) -> object:
    # pandas and NumPy spell a missing time as NaT, which subclasses datetime.
    return None if type(value).__name__ == "NaTType" else value.isoformat()


def _decimal(value: decimal.Decimal) -> object:
    number = float(value)
    if math.isinf(number) and value.is_finite():
        raise _Unrepresentable("is beyond the range of a float")
    return number


def _fields(value: object) -> object:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {item.name: getattr(value, item.name) for item in dataclasses.fields(value)}
    attributes = getattr(type(value), "__attrs_attrs__", None)
    if attributes is not None:
        return {item.name: getattr(value, item.name) for item in attributes}
    return NotImplemented


def _numpy(value: Any) -> object:
    # NumPy turns nanosecond times into integers, so read them as
    # microseconds, which Python's datetime holds.
    if value.dtype.kind == "M":
        value = value.astype("datetime64[us]")
    elif value.dtype.kind == "m":
        value = value.astype("timedelta64[us]")
    if isinstance(value, sys.modules["numpy"].ndarray):
        _check_items(int(value.size))
        return value.tolist()
    return value.item()


def _check_columns(columns: Iterable[object]) -> None:
    # A row object holds one value per name, so a repeated name loses a column.
    seen: set[object] = set()
    for column in columns:
        if column in seen:
            raise _Unrepresentable(f"is a table that repeats the column {column!r}")
        seen.add(column)


def _check_items(items: int) -> None:
    if items + 1 > MAX_JSON_VALUES:
        raise _JsonLimit(
            f"the value's {items:,} items hold more than {MAX_JSON_VALUES:,} JSON values, so "
            "filter or aggregate it"
        )


def _check_table(rows: int, columns: int) -> None:
    # Each row is an object with a key and a value for each column.
    if rows * (2 * columns + 1) + 1 > MAX_JSON_VALUES:
        raise _JsonLimit(
            f"the table's {rows:,} rows of {columns:,} columns hold more than "
            f"{MAX_JSON_VALUES:,} JSON values, so filter or aggregate it"
        )


def _polars_rows(frame: Any) -> object:
    _check_table(frame.height, frame.width)
    return frame.to_dicts()


def _pandas_rows(frame: Any) -> object:
    _check_columns(frame.columns)
    _check_table(*frame.shape)
    # Object columns keep missing values as None and NaN rather than pandas'
    # NA scalars, which are not JSON data.
    return frame.astype(object).where(frame.notna(), None).to_dict("records")


def _arrow_rows(table: Any) -> object:
    _check_columns(table.column_names)
    _check_table(table.num_rows, table.num_columns)
    return table.to_pylist()


def _listed(series: Any) -> object:
    _check_items(len(series))
    return series.to_list() if hasattr(series, "to_list") else series.to_pylist()


def _pandas_listed(series: Any) -> object:
    _check_items(len(series))
    return series.astype(object).where(series.notna(), None).tolist()


def _register_defaults(rules: RuleSet) -> None:
    rules.data(enum.Enum, lambda value: value.value)
    rules.data(datetime.date, _iso)
    rules.data(datetime.time, _iso)
    rules.data(datetime.timedelta, lambda value: value.total_seconds())
    rules.data(decimal.Decimal, _decimal)
    rules.data(uuid.UUID, str)
    rules.data(pathlib.PurePath, lambda value: value.as_posix())
    rules.data(set, _members)
    rules.data(frozenset, _members)
    rules.data(object, _fields)
    rules.data("numpy:generic", _numpy)
    rules.data("numpy:ndarray", _numpy)
    rules.data("polars:DataFrame", _polars_rows)
    rules.data("polars:Series", _listed)
    rules.data("pandas:DataFrame", _pandas_rows)
    rules.data("pandas:Series", _pandas_listed)
    rules.data("pyarrow:Table", _arrow_rows)
    rules.data("pyarrow:RecordBatch", _arrow_rows)
    rules.data("pyarrow:Array", _listed)
    rules.data("pyarrow:ChunkedArray", _listed)
    rules.data("pydantic:BaseModel", lambda value: value.model_dump(mode="python"))
    for text in ("text/plain", "text/markdown"):
        rules.media(str, text, str)
    for binary in (bytes, bytearray, memoryview):
        rules.media(binary, "application/octet-stream", bytes)
    rules.media("polars:DataFrame", _ARROW, _polars_arrow)
    rules.media("pandas:DataFrame", _ARROW, _pandas_arrow)
    rules.media("pyarrow:Table", _ARROW, _pyarrow_stream)
    rules.media("pyarrow:RecordBatch", _ARROW, _pyarrow_stream)
    rules.media("numpy:ndarray", _NPY, _npy)


DEFAULT_RULES = RuleSet()
_register_defaults(DEFAULT_RULES)


__all__ = [
    "DEFAULT_RULES",
    "MAX_ACCEPTED_MEDIA_TYPES",
    "MAX_JSON_VALUES",
    "MAX_SELECTOR_BYTES",
    "MAX_SELECTOR_STEPS",
    "MAX_SIZE_POINTS",
    "ReadSpec",
    "Representation",
    "RepresentationDependencyError",
    "RepresentationError",
    "RepresentationRenderError",
    "RepresentationRuleError",
    "RepresentationTooLarge",
    "RuleSet",
    "Rules",
    "SelectorError",
    "SelectorStep",
    "Size",
    "Transform",
    "ValueSelector",
    "is_text",
    "negotiate",
    "normalize_accept",
    "represent",
]
