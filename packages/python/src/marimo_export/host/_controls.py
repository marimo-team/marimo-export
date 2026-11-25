"""Control discovery, widget snapshots, and runtime writes for a host notebook."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Annotated

import anyio
import msgspec

from marimo_export._json import JsonObject, JsonValue, canonical_bytes, json_object, json_value

from ._client import HostError, segment
from ._editor import EditorWidgets, EditorWrite

if TYPE_CHECKING:
    from ._client import HostClient
    from ._values import Revision

_READ = "studio.widget.read"
_SEND = "studio.widget.send"
_RECEIPT_SECONDS = 300
_RECEIPT_LIMIT = 4096
_AUTO_TYPES = frozenset({"slider", "number", "checkbox", "switch", "radio", "dropdown"})


@dataclass(frozen=True, slots=True)
class WidgetState:
    """A runtime's frontend control values and open model notifications."""

    runtime_id: str
    values: JsonObject
    models: tuple[JsonValue, ...]

    @classmethod
    def _from_record(cls, data: JsonObject) -> WidgetState:
        runtime = data.get("runtime_id")
        models = data.get("models")
        if not isinstance(runtime, str) or not runtime or not isinstance(models, list):
            raise HostError("invalid-response", "The host returned an invalid widget snapshot.")
        return cls(runtime, json_object(data["values"]), tuple(json_value(m) for m in models))


@dataclass(frozen=True, slots=True)
class Control:
    """A named variable's rendered UI control and its frontend value domain."""

    name: str
    object_id: str
    plugin: str
    initial: JsonValue
    domain: JsonObject | None
    variable_id: str
    revision: Revision

    def accepts(self, value: JsonValue) -> bool:
        domain = self.domain
        if domain is None:
            return True
        if domain["kind"] == "options":
            choices = domain["values"]
            assert isinstance(choices, list)
            return any(canonical_bytes(value) == canonical_bytes(v) for v in choices)
        if not _numeric(value):
            return False
        start, stop, step = domain["start"], domain["stop"], domain["step"]
        assert isinstance(start, (int, float)) and isinstance(stop, (int, float))
        assert isinstance(step, (int, float)) and isinstance(value, (int, float))
        if not start <= value <= stop:
            return False
        position = (value - start) / step
        return math.isclose(position, round(position), abs_tol=1e-6, rel_tol=0)


def _numeric(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class _ControlHTML(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.started = False
        self.object_id: str | None = None
        self.plugin: str | None = None
        self.args: JsonObject = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.started:
            self.started = True
            if tag == "marimo-ui-element":
                self.object_id = dict(attrs).get("object-id")
            return
        if self.object_id and self.plugin is None:
            self.plugin = tag
            for key, raw in attrs:
                if key.startswith("data-") and raw is not None:
                    try:
                        value = json_value(json.loads(raw))
                    except ValueError:
                        value = raw
                    self.args[key.removeprefix("data-")] = value


def _control(name: str, html: str, variable_id: str, revision: Revision) -> Control | None:
    parser = _ControlHTML()
    parser.feed(html)
    parser.close()
    plugin = parser.plugin
    if not parser.object_id or not plugin:
        return None
    args = parser.args
    if args.get("kind") == "password" or args.get("disabled") is True or plugin == "marimo-file":
        return None
    initial = args.get("initial-value")
    domain: JsonObject | None = None
    if plugin in {"marimo-checkbox", "marimo-switch"}:
        domain = {"kind": "options", "values": [False, True]}
    elif plugin in {"marimo-dropdown", "marimo-radio"}:
        options = args.get("options")
        if isinstance(options, list):
            choices: list[JsonValue]
            if plugin == "marimo-dropdown":
                choices = [[option] for option in options]
                if args.get("allow-select-none"):
                    choices.insert(0, [])
            else:
                choices = [*options]
                if initial is None:
                    choices.insert(0, None)
            domain = {"kind": "options", "values": choices}
    elif plugin in {"marimo-slider", "marimo-number"}:
        start, stop, step = args.get("start"), args.get("stop"), args.get("step")
        if step is None and plugin == "marimo-slider":
            step = 1
        if (
            _numeric(start)
            and _numeric(stop)
            and _numeric(step)
            and isinstance(step, (int, float))
            and step > 0
        ):
            domain = {"kind": "range", "start": start, "stop": stop, "step": step}
    return Control(name, parser.object_id, plugin, initial, domain, variable_id, revision)


class _SetValues(msgspec.Struct, tag="set_values", tag_field="kind", forbid_unknown_fields=True):
    values: dict[str, object]


class _Invoke(msgspec.Struct, tag="invoke", tag_field="kind", forbid_unknown_fields=True):
    namespace: str
    name: str
    args: object


class _Update(msgspec.Struct, tag="update", tag_field="kind", forbid_unknown_fields=True):
    state: dict[str, object]
    buffer_paths: list[list[str | Annotated[int, msgspec.Meta(ge=0)]]]


class _Custom(msgspec.Struct, tag="custom", tag_field="kind", forbid_unknown_fields=True):
    content: object


class _Model(msgspec.Struct, tag="model", tag_field="kind", forbid_unknown_fields=True):
    model_id: Annotated[str, msgspec.Meta(min_length=1)]
    message: _Update | _Custom
    buffers: list[bytes]


def _validate_request(request: JsonObject) -> None:
    try:
        data = msgspec.json.decode(msgspec.json.encode(request), type=_SetValues | _Invoke | _Model)
    except msgspec.ValidationError as error:
        raise HostError("invalid-request", "The widget request has invalid fields.") from error
    if (
        isinstance(data, _Model)
        and isinstance(data.message, _Update)
        and len(data.message.buffer_paths) != len(data.buffers)
    ):
        raise HostError("invalid-request", "Each widget buffer needs one path.")


@dataclass(slots=True)
class _Receipt:
    digest: bytes
    scope: anyio.CancelScope
    settled: anyio.Event = field(default_factory=anyio.Event)
    answer: JsonObject | None = None
    error: HostError | None = None
    expires: float = math.inf


class WidgetChannel:
    """Read widget state and apply writes to the runtime identified by a notebook."""

    def __init__(self, host: HostClient) -> None:
        self.host = host
        self._editor = EditorWidgets(host)
        self._receipts: dict[str, _Receipt] = {}
        self._updates: dict[str, anyio.Lock] = {}
        self._closed = False

    async def aclose(self) -> None:
        self._closed = True
        receipts = tuple(self._receipts.values())
        for receipt in receipts:
            receipt.scope.cancel()
        for receipt in receipts:
            await receipt.settled.wait()
        self._receipts.clear()
        self._updates.clear()

    async def _served(self, notebook_id: str, operation: str) -> bool:
        capabilities = await self.host.capabilities(notebook_id)
        if self._closed:
            raise HostError("closed", "The widget channel is closed.")
        if operation in capabilities.served:
            return True
        if operation in capabilities.offered:
            raise HostError(
                "forbidden", "The notebook does not grant the widget operation.", status=403
            )
        if operation in capabilities.emulated:
            return False
        raise HostError(
            "unsupported-operation", "The host cannot perform the widget operation.", status=501
        )

    async def read(self, notebook_id: str) -> WidgetState:
        async def snapshot() -> JsonObject:
            if await self._served(notebook_id, _READ):
                return await self.host.request(
                    "GET", f"/notebooks/{segment(notebook_id)}/runtime/studio/widgets"
                )
            return await self._editor.read(notebook_id)

        try:
            with anyio.fail_after(self.host.timeout):
                return WidgetState._from_record(await snapshot())
        except TimeoutError as error:
            raise HostError("timeout", "Timed out reading the notebook's widgets.") from error

    async def send(self, notebook_id: str, request: JsonObject, *, key: str) -> JsonObject:
        """Submit a widget request and return the accepting runtime."""
        return await self._send(notebook_id, request, key=key, runtime_id=None)

    async def _send(
        self, notebook_id: str, request: JsonObject, *, key: str, runtime_id: str | None
    ) -> JsonObject:
        if not key or len(key) > 256 or not key.isascii() or not key.isprintable():
            raise HostError("invalid-request", "A widget write needs a printable request key.")
        request = json_object(request)
        _validate_request(request)
        if await self._served(notebook_id, _SEND):
            return await self.host.request(
                "POST",
                f"/notebooks/{segment(notebook_id)}/runtime/studio/widgets/send",
                body=request,
                key=key,
            )

        now = anyio.current_time()
        for old_key, receipt in tuple(self._receipts.items()):
            if now >= receipt.expires:
                del self._receipts[old_key]
        digest = hashlib.sha256(canonical_bytes([notebook_id, request])).digest()
        existing = self._receipts.get(key)
        if existing is not None:
            if existing.digest != digest:
                raise HostError("conflict", "The key identifies another widget write.", status=409)
            await existing.settled.wait()
            if existing.error is not None:
                raise existing.error
            return json_object(existing.answer)
        if len(self._receipts) >= _RECEIPT_LIMIT:
            raise HostError("busy", "The widget receipt window is full.")
        write = EditorWrite(request, key)
        receipt = self._receipts[key] = _Receipt(digest, anyio.CancelScope(shield=True))
        try:
            with receipt.scope, anyio.fail_after(self.host.timeout):
                receipt.answer = await self._editor.send(notebook_id, write, runtime_id)
            if receipt.answer is None:
                raise HostError("closed", "The widget channel closed during the write.")
            return json_object(receipt.answer)
        except HostError as error:
            receipt.error = HostError(error.code, str(error), status=error.status)
            raise
        except TimeoutError as error:
            receipt.error = HostError("timeout", "The widget write timed out.")
            raise receipt.error from error
        finally:
            # A lost response leaves delivery uncertain. Retrying this key must
            # never submit a second copy of a write that may have reached Python.
            if receipt.answer is None and receipt.error is None:
                receipt.error = HostError("uncertain", "The widget write outcome is unknown.")
            if write.submitted:
                receipt.expires = anyio.current_time() + _RECEIPT_SECONDS
            else:
                del self._receipts[key]
            receipt.settled.set()

    async def discover(
        self, notebook_id: str, names: Iterable[str] | None = None
    ) -> tuple[Control, ...]:
        """Resolve named controls, or discover variables with known finite control types."""
        variables = {}
        for event in await self.host.snapshot(notebook_id, kinds=("variable",)):
            if event.kind == "variable":
                variable = json_object(event.data["variable"])
                name = variable["name"]
                if isinstance(name, str):
                    variables[name] = variable
        if names is None:
            selected = [
                name
                for name, v in variables.items()
                if str(v.get("type")).split(".")[-1] in _AUTO_TYPES
            ]
        else:
            if isinstance(names, str):
                raise TypeError("names must be a collection of variable names")
            selected = list(dict.fromkeys(names))
        result: list[Control] = []
        for name in selected:
            variable = variables.get(name)
            if variable is None or not isinstance(variable.get("id"), str):
                raise HostError("not-found", f"No variable named {name!r} in the notebook.")
            read = await self.host.read_value(
                notebook_id, str(variable["id"]), accept=("text/html",)
            )
            from ._values import MediaHandle

            content = read.content
            if isinstance(content, MediaHandle):
                html = (await self.host.read_media(notebook_id, content)).decode("utf-8")
            else:
                html = content.data
            control = (
                _control(name, html, read.variable_id, read.revision)
                if content.mimetype == "text/html"
                else None
            )
            if control is not None:
                result.append(control)
            elif names is not None:
                raise HostError("invalid-control", f"{name!r} does not hold a recordable control.")
        return tuple(result)

    async def set_values(
        self, notebook_id: str, values: Mapping[str, JsonValue], *, key: str
    ) -> WidgetState:
        """Set named controls, wait for notebook work, then verify their frontend values."""
        state, _ = await self._apply(notebook_id, values, key=key)
        return state

    async def _apply(
        self,
        notebook_id: str,
        values: Mapping[str, JsonValue],
        *,
        key: str,
        expected: Mapping[str, tuple[Control, JsonValue]] | None = None,
        runtime_id: str | None = None,
        reapply: frozenset[str] = frozenset(),
    ) -> tuple[WidgetState, dict[str, Control]]:
        async with self._updates.setdefault(notebook_id, anyio.Lock()):
            return await self._set_values(
                notebook_id, json_object(values), key, expected, runtime_id, reapply
            )

    async def _set_values(
        self,
        notebook_id: str,
        requested: JsonObject,
        key: str,
        expected: Mapping[str, tuple[Control, JsonValue]] | None,
        runtime_id: str | None,
        reapply: frozenset[str],
    ) -> tuple[WidgetState, dict[str, Control]]:
        if not requested:
            return await self.read(notebook_id), {}
        capabilities = await self.host.capabilities(notebook_id)
        if not {"runtime.execute", "studio.variable.read"}.intersection(capabilities.served):
            raise HostError(
                "unsupported-operation", "Confirming a control update needs value reads."
            )
        before = await self.read(notebook_id)
        if runtime_id is not None and before.runtime_id != runtime_id:
            raise HostError("runtime-changed", "The control write lost its original runtime.")
        controls = await self.discover(notebook_id, requested)
        wire: JsonObject = {}
        for control in controls:
            value = requested[control.name]
            if expected is not None:
                previous, held = expected[control.name]
                actual = before.values.get(control.object_id, control.initial)
                if (
                    control.variable_id != previous.variable_id
                    or control.object_id != previous.object_id
                    or control.revision != previous.revision
                    or canonical_bytes(actual) != canonical_bytes(held)
                ):
                    raise HostError(
                        "conflict", f"Control {control.name!r} changed before the write."
                    )
            if not control.accepts(value):
                raise HostError("invalid-control", f"{control.name!r} rejects this frontend value.")
            wire[control.object_id] = value
        if (
            not reapply
            and expected is not None
            and all(
                canonical_bytes(before.values.get(control.object_id, control.initial))
                == canonical_bytes(requested[control.name])
                for control in controls
            )
        ):
            return before, {control.name: control for control in controls}
        runtime = await self._send(
            notebook_id,
            {"kind": "set_values", "values": wire},
            key=key,
            runtime_id=before.runtime_id,
        )
        if runtime.get("id") != before.runtime_id:
            raise HostError("runtime-changed", "The widget write reached a replacement runtime.")

        if "runtime.execute" in capabilities.served:
            # A plain marimo kernel dequeues scratch code after the update's reactive work.
            run = await self.host.execute(notebook_id, "pass", key=self.host.new_key())
            if run.get("runtime_id") != before.runtime_id:
                raise HostError("runtime-changed", "The control update lost its runtime.")
            completed = await self.host.follow_run(notebook_id, run["id"])
            if completed["state"]["outcome"]["kind"] != "succeeded":
                raise HostError("run-failed", "The control settlement run failed.")
        latest = {control.name: control for control in await self.discover(notebook_id, requested)}
        after = await self.read(notebook_id)
        if after.runtime_id != before.runtime_id:
            raise HostError("runtime-changed", "The control update lost its runtime.")
        if "runtime.execute" not in capabilities.served:
            # A scoped host permits revision-stamped reads. Confirm those reads
            # against its notebook snapshot before returning the frontend state.
            await self._confirm_revision(notebook_id, after.runtime_id, latest)
        for previous in controls:
            name = previous.name
            value = requested[name]
            control = latest[name]
            if (control.variable_id, control.object_id) != (
                previous.variable_id,
                previous.object_id,
            ):
                raise HostError("conflict", f"{name!r} was replaced during the widget update.")
            if name in reapply and control.revision == previous.revision:
                raise HostError(
                    "conflict", f"The recreated control {name!r} did not confirm its write."
                )
            actual = after.values.get(control.object_id, control.initial)
            if canonical_bytes(actual) != canonical_bytes(value):
                raise HostError(
                    "value-rejected", f"{name!r} did not settle at the requested value."
                )
        return after, latest

    async def _confirm_revision(
        self, notebook_id: str, runtime_id: str, controls: Mapping[str, Control]
    ) -> None:
        snapshot = await self.host.snapshot(notebook_id, kinds=("runtime", "run", "variable"))
        current = None
        revisions = {}
        for event in snapshot:
            if event.kind == "runtime":
                runtime = event.data["runtime"]
                if runtime["state"]["status"] == "ready":
                    current = runtime["id"]
            elif event.kind == "variable":
                variable = event.data["variable"]
                revisions[variable["id"]] = variable["revision"]
            elif event.kind == "run":
                run = event.data["run"]
                if run["runtime_id"] == runtime_id and run["state"]["status"] != "completed":
                    raise HostError("conflict", "The notebook is still executing after the update.")
        if current != runtime_id:
            raise HostError("runtime-changed", "The control update lost its runtime.")
        for control in controls.values():
            if revisions.get(control.variable_id) != msgspec.to_builtins(control.revision):
                raise HostError("conflict", "The control changed during its confirming read.")
