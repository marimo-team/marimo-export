"""Kernel-side value selection, transform, and transport for a host scratch execution."""

import base64
import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from marimo_export.values import (
        RepresentationError,
        RepresentationRuleError,
        RepresentationTooLarge,
        Rules,
        Size,
        Transform,
        _load_rules,
        _SourceError,
        _transformed,
        _TransformFailed,
        represent,
    )


def _selected(value: Any, tokens: Sequence[str]) -> Any:
    for token in tokens:
        index = token.isascii() and token.isdecimal() and (token == "0" or token[0] != "0")
        if isinstance(value, Mapping):
            if token in value:
                value = value[token]
            elif index and int(token) in value:
                value = value[int(token)]
            else:
                raise KeyError(token)
        elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            if not index:
                raise KeyError(token)
            value = value[int(token)]
        elif token.isidentifier() and not token.startswith("_"):
            value = getattr(value, token)
        else:
            raise KeyError(token)
    return value


class _Envelope:
    def __init__(self, nonce: str, **fields: object):
        self.text = json.dumps({"read": nonce, **fields}, ensure_ascii=True, allow_nan=False)

    def _mime_(self) -> tuple[str, str]:
        return "application/json", self.text


class _Answer:
    """One run of a read: the transformed value and its representation.

    ``representation`` is ``None`` for a display answer, which the host
    renders from ``value``. ``key()`` identifies the answer by its kind and
    bytes: the representation's, or those of the display form
    ``represent()`` gives.
    """

    def __init__(self, value: Any, rules: list[Any], representation: Any) -> None:
        self.value = value
        self.rules = rules
        self.representation = representation

    def key(self) -> tuple[str, bytes]:
        if self.representation is None:
            return "display", represent(self.value, ("*/*",)).data
        return self.representation.media_type, self.representation.data


def _answer(selected: Any, request: dict[str, Any]) -> _Answer:
    """Load the rules in fresh namespaces, apply the transform, and answer the accept list."""
    rules = [_load_rules(Rules(**source)) for source in request["rules"]]
    transform = None if request["transform"] is None else Transform(**request["transform"])
    value = selected if transform is None else _transformed(transform, selected)
    return _Answer(value, rules, _represented(value, rules, request))


def _represented(value: Any, rules: list[Any], request: dict[str, Any]) -> Any:
    accept = request["accept"]
    concrete = accept[: accept.index("*/*")] if "*/*" in accept else accept
    if not concrete:
        return None
    size = None if request["size"] is None else Size(**request["size"])
    try:
        return _fitting(value, concrete, rules, size, request["limit"])
    except RepresentationRuleError:
        raise
    except RepresentationError:
        # Only a missing or oversized representation leaves the display form.
        if len(concrete) < len(accept):
            return None
        raise


def read_value(namespace: dict[str, Any], request: dict[str, Any]) -> Any:
    nonce = request["nonce"]

    def failed(code: str, message: str, **fields: object) -> _Envelope:
        return _Envelope(nonce, kind="error", code=code, message=message, **fields)

    try:
        selected = _selected(namespace[request["name"]], request["tokens"])
    except (LookupError, AttributeError):
        return failed("not-found", "Variable or pointer is missing.")
    except Exception as error:
        return failed(
            "read-failed", f"Selecting the pointer raised {type(error).__name__}: {error}."
        )
    try:
        first = _answer(selected, request)
    except _SourceError as error:
        return failed("invalid-request", str(error))
    except (_TransformFailed, RepresentationRuleError) as error:
        return failed("read-failed", str(error))
    except RepresentationError as error:
        return failed(
            "too-large" if isinstance(error, RepresentationTooLarge) else "not-acceptable",
            str(error),
            path=error.path,
            value_type=error.value_type,
            available=list(error.available),
            fix=error.fix,
        )
    caller = request["transform"] is not None or (
        request["rules"] and first.representation is not None
    )
    if request["start"] == 0 and caller:
        changed = _changed_source(selected, first, request)
        if changed is not None:
            return failed("nondeterministic", changed)
    representation = first.representation
    if representation is None:
        return first.value
    data = representation.data
    start = request["start"]
    chunk = data[start : start + request["slice"]]
    return _Envelope(
        nonce,
        kind="bytes",
        mimetype=representation.media_type,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        start=start,
        data=base64.b64encode(chunk).decode("ascii"),
        width=representation.width,
        height=representation.height,
    )


def _fitting(value: Any, concrete: Sequence[str], rules: list[Any], size: Any, limit: int) -> Any:
    """Represent ``value`` in the first accepted type whose bytes fit within ``limit``."""
    remaining = tuple(concrete)
    oversized: list[str] = []
    while remaining:
        try:
            representation = represent(value, remaining, rules=rules, size=size)
        except RepresentationRuleError:
            raise
        except RepresentationError:
            if not oversized:
                raise
            break
        if len(representation.data) <= limit:
            return representation
        oversized.append(f"{representation.media_type} ({len(representation.data):,} bytes)")
        remaining = remaining[remaining.index(representation.media_type) + 1 :]
    name = f"{type(value).__module__}:{type(value).__qualname__}"
    raise RepresentationTooLarge(
        f"{name} exceeds the read limit of {limit:,} bytes as {', '.join(oversized)}.",
        value_type=name,
        accept=concrete,
        available=[item.partition(" ")[0] for item in oversized],
        fix="a larger max_bytes, or a pointer or a transform that filters or aggregates the value",
    )


def _changed_source(selected: Any, first: _Answer, request: dict[str, Any]) -> str | None:
    """Run the whole read again and name the source whose output changed, if any.

    The second run loads the rules again, so a rule that captures state when
    it registers shows up as a change. A display answer compares the display
    form ``represent()`` gives for both values.
    """
    try:
        again = _answer(selected, request)
    except (_SourceError, _TransformFailed, RepresentationError) as error:
        return f"A second run over the same value revision failed: {error}"
    kind, data = first.key()
    if again.key() == (kind, data):
        return None
    transform = request["transform"]
    files = [source["filename"] for source in request["rules"]]
    if transform is not None and files and first.representation is not None:
        # The second run's rules reproduce the first value's bytes only when
        # the transform is what changed.
        try:
            rerun = _represented(first.value, again.rules, request)
            blame_transform = rerun is not None and (rerun.media_type, rerun.data) == (kind, data)
        except RepresentationError:
            blame_transform = False
    else:
        blame_transform = transform is not None
    source = (
        f"The transform in {transform['filename']}"
        if blame_transform
        else f"The rules in {', '.join(files)}"
        if files
        else f"The {kind} representation"
    )
    return (
        f"{source} gave different {kind} bytes on two runs over the same "
        "value revision, so it is nondeterministic."
    )
