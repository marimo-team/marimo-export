"""Read and write marimo UI controls through an editor kiosk session.

`MarimoWidgetDriver` resolves each control from the HTML its variable renders,
reads the value Python holds through the notebook's value reader, and writes
values through a widget channel. `MarimoWidgetChannel` is marimo's editor
kiosk channel. Another adapter can drive the same controls over its own
channel.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import TYPE_CHECKING, Any, Protocol

import anyio
import msgspec

from marimo_export._json import (
    JsonObject,
    JsonValue,
    canonical_bytes,
    decode_json,
    json_object,
    json_value,
    portable_json_value,
)

from ._adapters import ClosedDriver, DeniedDriver, InputSnapshot
from ._client import HostError
from ._controls import Control, WidgetState, numeric, validate_widget_request
from ._marimo_editor import EditorWidgets, EditorWrite
from ._values import MediaHandle, Revision

if TYPE_CHECKING:
    from ._adapters import AdapterContext, ValueReader
    from ._client import HostClient, HostEvent

_RECEIPT_SECONDS = 300
_RECEIPT_LIMIT = 4096
_AUTO_TYPES = frozenset({"slider", "number", "checkbox", "switch", "radio", "dropdown"})
# The public attribute that gives each plugin's Python value in the frontend's
# format. A dropdown's frontend value is the list of its selected key.
_READS = {
    "marimo-slider": "/value",
    "marimo-number": "/value",
    "marimo-checkbox": "/value",
    "marimo-switch": "/value",
    "marimo-dropdown": "/selected_key",
}
_TRANSPORT = frozenset({"connection-failed", "timeout", "closed", "host-error"})


class WidgetChannel(Protocol):
    """Read a runtime's widget state and deliver widget requests to it."""

    async def read(self, notebook_id: str) -> WidgetState: ...

    async def send(
        self,
        notebook_id: str,
        request: JsonObject,
        *,
        key: str,
        runtime_id: str | None = None,
        submitted: Callable[[], None] | None = None,
    ) -> JsonObject:
        """Deliver a request and return the accepting runtime record.

        `runtime_id` requires the current runtime to have that ID. `submitted`
        is called once the request may have reached the runtime.
        """
        ...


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
            numeric(start)
            and numeric(stop)
            and numeric(step)
            and isinstance(step, (int, float))
            and step > 0
        ):
            domain = {"kind": "range", "start": start, "stop": stop, "step": step}
    return Control(name, parser.object_id, plugin, initial, domain, variable_id, revision)


@dataclass(slots=True)
class _Receipt:
    digest: bytes
    scope: anyio.CancelScope
    settled: anyio.Event = field(default_factory=anyio.Event)
    answer: JsonObject | None = None
    error: HostError | None = None
    expires: float = math.inf


class _KioskState:
    """Idempotency receipts and the editor session shared by one client's channels."""

    def __init__(self, client: HostClient) -> None:
        self.editor = EditorWidgets(client)
        self.receipts: dict[str, _Receipt] = {}
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True
        receipts = tuple(self.receipts.values())
        for receipt in receipts:
            receipt.scope.cancel()
        for receipt in receipts:
            await receipt.settled.wait()
        self.receipts.clear()


class MarimoWidgetChannel:
    """Deliver widget requests through marimo's editor kiosk session.

    The kiosk has no idempotency keys. The channel keeps a receipt for each
    key it submitted, so a retried key returns the first outcome and never
    submits the request again.
    """

    def __init__(self, client: HostClient) -> None:
        if not client.editor_access:
            raise HostError("unsupported-operation", "The kiosk channel needs editor access.")
        self.client = client
        self._state = client.shared(_KioskState, lambda: _KioskState(client))

    async def read(self, notebook_id: str) -> WidgetState:
        if self._state.closed:
            raise HostError("closed", "The widget channel is closed.")
        try:
            with anyio.fail_after(self.client.timeout):
                return WidgetState.from_record(await self._state.editor.read(notebook_id))
        except TimeoutError as error:
            raise HostError("timeout", "Timed out reading the notebook's widgets.") from error

    async def send(
        self,
        notebook_id: str,
        request: JsonObject,
        *,
        key: str,
        runtime_id: str | None = None,
        submitted: Callable[[], None] | None = None,
    ) -> JsonObject:
        if not key or len(key) > 256 or not key.isascii() or not key.isprintable():
            raise HostError("invalid-request", "A widget write needs a printable request key.")
        request = json_object(request)
        validate_widget_request(request)
        state = self._state
        if state.closed:
            raise HostError("closed", "The widget channel is closed.")
        now = anyio.current_time()
        for old_key, receipt in tuple(state.receipts.items()):
            if now >= receipt.expires:
                del state.receipts[old_key]
        digest = hashlib.sha256(canonical_bytes([notebook_id, request])).digest()
        existing = state.receipts.get(key)
        if existing is not None:
            if existing.digest != digest:
                raise HostError("conflict", "The key identifies another widget write.", status=409)
            await existing.settled.wait()
            if existing.error is not None:
                raise existing.error
            return json_object(existing.answer)
        if len(state.receipts) >= _RECEIPT_LIMIT:
            raise HostError("busy", "The widget receipt window is full.")
        write = EditorWrite(request, key)
        receipt = state.receipts[key] = _Receipt(digest, anyio.CancelScope(shield=True))
        try:
            with receipt.scope, anyio.fail_after(self.client.timeout):
                receipt.answer = await state.editor.send(notebook_id, write, runtime_id)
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
                if submitted is not None:
                    submitted()
            else:
                del state.receipts[key]
            receipt.settled.set()


class _Unknown:
    """The value Python holds when the host lets the driver determine none."""


_UNKNOWN = _Unknown()


def _locks() -> dict[str, anyio.Lock]:
    return {}


class MarimoWidgetDriver:
    """Drive marimo UI controls through a widget channel and a value reader.

    The driver resolves a control from the HTML its variable renders. It
    checks a write's expected bindings before sending, so a change between
    that check and the write lands after it: `atomic_cas` is False.
    """

    atomic_cas = False

    def __init__(self, context: AdapterContext, channel: WidgetChannel) -> None:
        self.context = context
        self.client = context.client
        self.channel = channel
        self._controls: dict[str, tuple[Revision, Control | None]] = {}
        self._values: dict[str, tuple[Revision, JsonValue | _Unknown]] = {}
        self._updates = context.client.shared(MarimoWidgetDriver, _locks)

    def _reader(self) -> ValueReader:
        reader = self.context.drivers().values
        if reader is None or isinstance(reader, ClosedDriver):
            raise HostError(
                "forbidden" if isinstance(reader, DeniedDriver) else "unsupported-operation",
                "Resolving a marimo control needs a value read of its HTML.",
            )
        return reader

    async def read_state(
        self,
        notebook_id: str,
        *,
        names: Collection[str] | None = None,
        snapshot: tuple[HostEvent, ...] | None = None,
    ) -> InputSnapshot:
        if isinstance(names, str):
            raise TypeError("names must be a collection of variable names")
        controls = await self._resolve(notebook_id, names, snapshot, strict=False)
        held = {
            name: await self._python(notebook_id, control) for name, control in controls.items()
        }
        # The widget read comes last, so a read that completes observed every binding.
        state = await self.channel.read(notebook_id)
        return _snapshot(controls, state, held)

    async def _variables(
        self, notebook_id: str, snapshot: tuple[HostEvent, ...] | None
    ) -> dict[str, dict[str, Any]]:
        if snapshot is None:
            snapshot = await self.client.snapshot(notebook_id, kinds=("variable",))
        variables = {}
        for event in snapshot:
            if event.kind == "variable":
                variable = json_object(event.data["variable"])
                name = variable["name"]
                if isinstance(name, str):
                    variables[name] = variable
        return variables

    async def _resolve(
        self,
        notebook_id: str,
        names: Collection[str] | None,
        snapshot: tuple[HostEvent, ...] | None,
        *,
        strict: bool,
        fresh: bool = False,
    ) -> dict[str, Control]:
        """Resolve named controls, or discover variables with known finite control types.

        Discovery leaves out a variable the host refuses to let this client
        read. A named control that the host refuses raises `forbidden`. A
        strict resolution raises for a name that holds no control.
        """
        variables = await self._variables(notebook_id, snapshot)
        if names is None:
            selected = [
                name
                for name, v in variables.items()
                if str(v.get("type")).split(".")[-1] in _AUTO_TYPES
            ]
        else:
            selected = list(dict.fromkeys(names))
        result: dict[str, Control] = {}
        for name in selected:
            variable = variables.get(name)
            variable_id = None if variable is None else variable.get("id")
            if variable is None or not isinstance(variable_id, str):
                if strict:
                    raise HostError("not-found", f"No variable named {name!r} in the notebook.")
                continue
            try:
                control = await self._control(notebook_id, name, variable_id, variable, fresh=fresh)
            except HostError as error:
                if names is None and error.code == "forbidden":
                    continue
                if strict or error.code != "not-found":
                    raise
                continue
            if control is not None:
                result[name] = control
            elif strict:
                raise HostError("invalid-control", f"{name!r} does not hold a recordable control.")
        return result

    async def _control(
        self,
        notebook_id: str,
        name: str,
        variable_id: str,
        variable: Mapping[str, Any],
        *,
        fresh: bool = False,
    ) -> Control | None:
        row = variable.get("revision")
        if not fresh and isinstance(row, dict):
            cached = self._controls.get(variable_id)
            revision = Revision(str(row.get("execution_id")), int(row.get("update", -1)))
            if (
                cached is not None
                and cached[0] == revision
                and (cached[1] is None or cached[1].name == name)
            ):
                return cached[1]
        reader = self._reader()
        read = await reader.read(
            notebook_id, variable_id, variable_name=name, accept=("text/html",)
        )
        content = read.content
        if isinstance(content, MediaHandle):
            html = (await reader.read_media(notebook_id, content)).decode("utf-8")
        else:
            html = content.data
        control = (
            _control(name, html, read.variable_id, read.revision)
            if content.mimetype == "text/html"
            else None
        )
        self._controls[variable_id] = (read.revision, control)
        return control

    async def _python(self, notebook_id: str, control: Control) -> JsonValue | _Unknown:
        """Read the value Python holds for a never-set control, in the frontend's format."""
        pointer = _READS.get(control.plugin)
        if control.revision.update or pointer is None:
            return _UNKNOWN
        cached = self._values.get(control.variable_id)
        if cached is not None and cached[0] == control.revision:
            return cached[1]
        value = await self._read_python(notebook_id, control, pointer)
        self._values[control.variable_id] = (control.revision, value)
        return value

    async def _read_python(
        self, notebook_id: str, control: Control, pointer: str
    ) -> JsonValue | _Unknown:
        try:
            reader = self._reader()
            read = await reader.read(
                notebook_id,
                control.variable_id,
                variable_name=control.name,
                pointer=pointer,
                accept=("application/json",),
            )
            media = read.content
            if read.revision != control.revision or media.mimetype != "application/json":
                return _UNKNOWN
            data = (
                await reader.read_media(notebook_id, media)
                if isinstance(media, MediaHandle)
                else media.data
            )
            value: JsonValue = portable_json_value(decode_json(data, control.name), control.name)
        except HostError as error:
            if _failed_server(error):
                raise
            # A host can refuse the read, as a view that declares only its own
            # selectors does, or find no accepted representation.
            return _UNKNOWN
        except (TypeError, ValueError):
            return _UNKNOWN
        if control.plugin == "marimo-dropdown":
            value = [] if value is None else [value]
        return value if control.accepts(value) else _UNKNOWN

    async def set_values(
        self,
        notebook_id: str,
        values: Mapping[str, JsonValue],
        *,
        expected: InputSnapshot | None = None,
        key: str | None = None,
        submitted: Callable[[], None] | None = None,
    ) -> InputSnapshot:
        """Set named controls, wait for notebook work, then verify their frontend values.

        With `expected`, the write proceeds only while each named control
        keeps the expected variable ID, object ID, and revision and shows the
        expected value, and while the runtime keeps `expected.runtime_id`.
        Otherwise it raises `conflict` or `runtime-changed` before sending.
        When every control already shows its requested value, the call
        returns without writing, unless a control never set since its cell
        ran might hold another value in Python. Such a control must report a
        new revision after the write, or the call raises `conflict`.

        A named control recreated while the write runs, as when the write
        reruns the cell that builds it from another named control, is written
        again at its new binding. One that another client wrote after the
        recreation raises `conflict`. Each control must then show its
        requested value.

        `submitted` is called at most once, whenever the driver cannot rule
        out that this call's write reached the runtime. Cancellation stops
        the call until it sends the first write. After that, the call
        finishes confirming or raises.
        """
        requested = json_object(dict(values))
        guard: dict[str, tuple[Control, JsonValue]] | None = None
        reapply: frozenset[str] = frozenset()
        runtime_id = None
        if expected is not None:
            if not set(requested) <= set(expected.controls) or not set(requested) <= set(
                expected.values
            ):
                raise ValueError("expected must bind each control in values.")
            guard = {name: (expected.controls[name], expected.values[name]) for name in requested}
            runtime_id = expected.runtime_id
            # A control that shows a value Python does not hold was recreated
            # under its frontend value. Writing it needs a confirming revision.
            reapply = frozenset(
                name
                for name in requested
                if expected.controls[name].revision.update == 0
                and (
                    name not in expected.held
                    or (
                        canonical_bytes(expected.held[name]) != canonical_bytes(requested[name])
                        and canonical_bytes(expected.held[name])
                        != canonical_bytes(expected.values[name])
                    )
                )
            )
        async with self._updates.setdefault(notebook_id, anyio.Lock()):
            state, controls = await self._set_values(
                notebook_id,
                requested,
                key or self.client.new_key(),
                guard,
                runtime_id,
                reapply,
                submitted,
            )
        return _snapshot(controls, state, None)

    async def _set_values(
        self,
        notebook_id: str,
        requested: JsonObject,
        key: str,
        expected: Mapping[str, tuple[Control, JsonValue]] | None,
        runtime_id: str | None,
        reapply: frozenset[str],
        submitted: Callable[[], None] | None,
    ) -> tuple[WidgetState, dict[str, Control]]:
        if not requested:
            return await self.channel.read(notebook_id), {}
        capabilities = await self.client.capabilities(notebook_id)
        self._reader()
        before = await self.channel.read(notebook_id)
        if runtime_id is not None and before.runtime_id != runtime_id:
            raise HostError("runtime-changed", "The control write lost its original runtime.")
        latest = await self._resolve(notebook_id, requested, None, strict=True)
        for name, control in latest.items():
            if expected is not None:
                previous, held = expected[name]
                actual = before.values.get(control.object_id, control.initial)
                if (
                    control.variable_id != previous.variable_id
                    or control.object_id != previous.object_id
                    or control.revision != previous.revision
                    or canonical_bytes(actual) != canonical_bytes(held)
                ):
                    raise HostError("conflict", f"Control {name!r} changed before the write.")
            if not control.accepts(requested[name]):
                raise HostError("invalid-control", f"{name!r} rejects this frontend value.")
        if (
            not reapply
            and expected is not None
            and all(
                canonical_bytes(before.values.get(control.object_id, control.initial))
                == canonical_bytes(requested[name])
                for name, control in latest.items()
            )
        ):
            return before, latest

        notified = False

        def notify() -> None:
            nonlocal notified
            if submitted is not None and not notified:
                notified = True
                submitted()

        settle = "runtime.execute" in capabilities.permitted
        # From the first send on, the write may reach the runtime. A cancelled
        # caller still waits for the confirmation, which each request bounds by
        # the host timeout, so it never leaves a write it cannot attribute.
        with anyio.CancelScope(shield=True):
            pending, renew = dict(latest), reapply
            for attempt in range(len(requested)):
                written = dict(latest)
                if attempt:
                    # Each write in this call needs its own request key.
                    key = hashlib.sha256(f"{key}\n{attempt}".encode()).hexdigest()
                values = {control.object_id: requested[name] for name, control in pending.items()}
                runtime = await self.channel.send(
                    notebook_id,
                    {"kind": "set_values", "values": values},
                    key=key,
                    runtime_id=before.runtime_id,
                    submitted=notify,
                )
                if runtime.get("id") != before.runtime_id:
                    raise HostError(
                        "runtime-changed", "The widget write reached a replacement runtime."
                    )
                after, latest = await self._settle(
                    notebook_id, settle, before.runtime_id, requested
                )
                # The write reruns the cells that read the written controls. A
                # requested control built from another one is recreated at its
                # constructor value, with update 0, and is written again at its new
                # binding. A recreation by another client before this read looks the
                # same. A recreated control that has since been written is another
                # client's.
                pending = {
                    name: control
                    for name, control in latest.items()
                    if (control.variable_id, control.object_id)
                    != (written[name].variable_id, written[name].object_id)
                }
                for name, control in pending.items():
                    if control.revision.update:
                        raise HostError(
                            "conflict", f"{name!r} changed after the write recreated it."
                        )
                    if not control.accepts(requested[name]):
                        raise HostError("invalid-control", f"{name!r} rejects this frontend value.")
                for name, control in latest.items():
                    if name in pending:
                        continue
                    if name in renew and control.revision == written[name].revision:
                        raise HostError(
                            "conflict", f"The recreated control {name!r} did not confirm its write."
                        )
                    actual = after.values.get(control.object_id, control.initial)
                    if canonical_bytes(actual) != canonical_bytes(requested[name]):
                        raise HostError(
                            "value-rejected", f"{name!r} did not settle at the requested value."
                        )
                if not pending:
                    break
                renew = frozenset(pending)
            else:
                raise HostError(
                    "conflict", f"{min(pending)!r} was replaced during the widget update."
                )
        return after, latest

    async def _settle(
        self,
        notebook_id: str,
        execute: bool,
        runtime_id: str,
        requested: JsonObject,
    ) -> tuple[WidgetState, dict[str, Control]]:
        if execute:
            # A plain marimo kernel dequeues scratch code after the update's reactive work.
            run = await self.client.execute(notebook_id, "pass", key=self.client.new_key())
            if run.get("runtime_id") != runtime_id:
                raise HostError("runtime-changed", "The control update lost its runtime.")
            completed = await self.client.follow_run(notebook_id, run["id"])
            if completed["state"]["outcome"]["kind"] != "succeeded":
                raise HostError("run-failed", "The control settlement run failed.")
            latest = await self._resolve(notebook_id, requested, None, strict=True)
            after = await self.channel.read(notebook_id)
            if after.runtime_id != runtime_id:
                raise HostError("runtime-changed", "The control update lost its runtime.")
            return after, latest
        # Without scratch execution, bypass cached bindings so the confirming
        # read serializes behind the host's kernel queue.
        latest = await self._resolve(notebook_id, requested, None, strict=True, fresh=True)
        after = await self.channel.read(notebook_id)
        if after.runtime_id != runtime_id:
            raise HostError("runtime-changed", "The control update lost its runtime.")
        active = await self._confirm_revision(
            notebook_id, after.runtime_id, latest, allow_active=True
        )
        if active:
            for run_id in active:
                await self.client.follow_run(notebook_id, run_id)
            latest = await self._resolve(notebook_id, requested, None, strict=True, fresh=True)
            after = await self.channel.read(notebook_id)
            if after.runtime_id != runtime_id:
                raise HostError("runtime-changed", "The control update lost its runtime.")
            await self._confirm_revision(notebook_id, after.runtime_id, latest, allow_active=False)
        return after, latest

    async def _confirm_revision(
        self,
        notebook_id: str,
        runtime_id: str,
        controls: Mapping[str, Control],
        *,
        allow_active: bool = False,
    ) -> tuple[str, ...]:
        snapshot = await self.client.snapshot(notebook_id, kinds=("runtime", "run", "variable"))
        current = None
        revisions = {}
        active: list[str] = []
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
                    if not allow_active:
                        raise HostError(
                            "conflict", "The notebook is still executing after the update."
                        )
                    active.append(run["id"])
        if current != runtime_id:
            raise HostError("runtime-changed", "The control update lost its runtime.")
        if active:
            return tuple(active)
        for control in controls.values():
            if revisions.get(control.variable_id) != msgspec.to_builtins(control.revision):
                raise HostError("conflict", "The control changed during its confirming read.")
        return ()


def _snapshot(
    controls: Mapping[str, Control],
    state: WidgetState,
    held: Mapping[str, JsonValue | _Unknown] | None,
) -> InputSnapshot:
    shown = {
        name: state.values.get(control.object_id, control.initial)
        for name, control in controls.items()
    }
    pythons: dict[str, JsonValue] = {}
    for name, control in controls.items():
        python = shown[name] if held is None else _held(control, shown[name], held[name])
        if not isinstance(python, _Unknown):
            pythons[name] = python
    return InputSnapshot(
        controls=dict(controls),
        values=shown,
        widgets=state,
        runtime_id=state.runtime_id,
        revisions={name: control.revision.update for name, control in controls.items()},
        held=pythons,
    )


def _held(control: Control, shown: JsonValue, value: JsonValue | _Unknown) -> JsonValue | _Unknown:
    """Return the frontend value that matches the value Python holds for `control`."""
    if control.revision.update:
        # A write sets the frontend value and the Python value together.
        return shown
    if not isinstance(value, _Unknown):
        return value
    # A rerun recreates a control at its constructor value while the frontend
    # keeps a value set on the prior instance. When the two agree, the control
    # holds that value unless it views an element another client set directly.
    return shown if canonical_bytes(shown) == canonical_bytes(control.initial) else _UNKNOWN


def _failed_server(error: HostError) -> bool:
    """Whether a request failed in transport or on the server, as opposed to a refusal."""
    if error.code in _TRANSPORT:
        return True
    # 501 is the host refusing an operation it does not implement.
    return error.status is not None and error.status >= 500 and error.status != 501
