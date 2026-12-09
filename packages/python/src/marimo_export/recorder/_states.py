"""Apply named notebook input vectors and restore the captured baseline."""

from __future__ import annotations

from collections.abc import (
    AsyncGenerator,
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Mapping,
)
from contextlib import asynccontextmanager
from dataclasses import dataclass
from fractions import Fraction
from functools import partial
from typing import Any, Literal

import anyio

from marimo_export._diagnostics import record_cleanup_failure
from marimo_export._json import (
    JsonObject,
    JsonValue,
    canonical_bytes,
    decode_json,
    portable_json_object,
    portable_json_value,
)
from marimo_export._limits import MAX_STATES
from marimo_export.host import HostClient, HostError, HostEvent, MediaHandle
from marimo_export.host.experimental import (
    ClosedDriver,
    Control,
    HostAdapter,
    HostDrivers,
    InputDriver,
    InputSnapshot,
    OverridePlan,
    SourceOverrideDriver,
    ValueReader,
    require_driver,
    resolve_drivers,
)
from marimo_export.operation import DETACHED, Export
from marimo_export.spec import StateSpace


@dataclass(slots=True)
class _Owner:
    cell: dict[str, Any]
    names: tuple[str, ...]
    etag: str
    pending: str | None = None


_Kind = Literal["baseline", "written", "rebound", "unconfirmed", "foreign"]
_Phase = Literal["settled", "moving", "restoring"]
_Event = Literal["move", "restore", "read"]
# A read settles the driver. Recorder work the host may have accepted unsettles it.
_NEXT: dict[_Event, _Phase] = {"read": "settled", "move": "moving", "restore": "restoring"}


class _Unknown:
    """The value Python holds when the host lets the recorder determine none."""


_UNKNOWN = _Unknown()


@dataclass(frozen=True, slots=True)
class _Held:
    """Who owns a control's current value, with the binding the recorder last saw.

    `baseline`: the recorder has not changed the control.
    `written`: the recorder's write confirmed `value` at `control`.
    `rebound`: the recorder's run or write recreated the control.
    `unconfirmed`: the recorder sent a write whose outcome it never observed.
    `foreign`: another client changed the control. `conflict` records that
    the recorder had changed it first, or that recorder work replaced it.

    `value` is the frontend value read with `control`, and `python` is the
    frontend value that matches what Python holds. `control` is `None` while
    the control is undefined. `revision` is the write counter the input
    driver reported with `control`, which a write sends as its expectation.
    """

    kind: _Kind
    control: Control | None
    value: JsonValue
    python: JsonValue | _Unknown
    conflict: bool = False
    revision: int | None = None


def _records(snapshot: tuple[HostEvent, ...], kind: str) -> dict[str, dict[str, Any]]:
    return {
        record["id"]: record
        for event in snapshot
        if event.kind == kind
        for record in [event.data[kind]]
    }


def _document(snapshot: tuple[HostEvent, ...]) -> dict[str, Any]:
    for event in snapshot:
        if event.kind == "document":
            document = event.data["document"]
            if isinstance(document, dict) and isinstance(document.get("etag"), str):
                return document
    raise HostError("invalid-response", "The notebook has no document revision.")


def _instance(control: Control) -> tuple[str, str, str]:
    return control.variable_id, control.object_id, control.revision.execution_id


def _same(held: _Held, control: Control | None, value: JsonValue, revision: int | None) -> bool:
    if held.control is None or control is None:
        return held.control is control
    return (control.variable_id, control.object_id, control.revision, revision) == (
        held.control.variable_id,
        held.control.object_id,
        held.control.revision,
        held.revision,
    ) and canonical_bytes(value) == canonical_bytes(held.value)


def _differs(left: JsonValue, right: JsonValue) -> bool:
    return canonical_bytes(left) != canonical_bytes(right)


def _determined(name: str, python: JsonValue | _Unknown) -> JsonValue:
    if isinstance(python, _Unknown):
        raise HostError(
            "invalid-control",
            f"The value of control {name!r} cannot be determined: its frontend value differs "
            "from its constructor value, and the host grants no read of its value. Set the "
            "control once, or grant a read of its value.",
        )
    return python


def _usable(driver: object) -> bool:
    return driver is not None and not isinstance(driver, ClosedDriver)


def _python(snapshot: InputSnapshot, name: str) -> JsonValue | _Unknown:
    return snapshot.held.get(name, _UNKNOWN)


def _runtime(snapshot: tuple[HostEvent, ...]) -> str | None:
    return next(
        (
            row["id"]
            for row in _records(snapshot, "runtime").values()
            if row["state"]["status"] == "ready"
        ),
        None,
    )


class StateDriver:
    """Move a notebook through input vectors and restore its captured baseline.

    Each declared control has one `_Held` record. Restoration also tracks
    discovered controls with known baseline values so it can restore them
    if an input change recreates them. Each state writes its declared controls.
    The driver phase tracks the effects of pending recorder work.

    | Phase       | Meaning                                                    |
    | ----------- | ---------------------------------------------------------- |
    | `settled`   | Every record matches the last complete read.               |
    | `moving`    | The host may have accepted a state's run or widget write.  |
    | `restoring` | The host may have accepted restoration's run or write.     |

    `_shift()` changes the phase and `_observe()` changes the records from a
    complete read. A write's submission and confirmation update the records
    of the controls it names. Restoration stops after two consecutive failed
    host requests, so it never works after an unread interval.
    """

    def __init__(
        self,
        host: HostClient,
        notebook: str,
        states: StateSpace | None,
        ordinary: Collection[str],
        export: Export = DETACHED,
    ) -> None:
        self.host = host
        self.drivers = HostDrivers()
        self.export = export
        self.notebook = notebook
        self.default = states.default_state if states is not None else "default"
        self._rows = states.states if states is not None else {"default": {}}
        if isinstance(ordinary, (str, Mapping)) or not isinstance(ordinary, Collection):
            raise TypeError("ordinary must be a collection of variable names.")
        if any(not isinstance(name, str) or not name.strip() for name in ordinary):
            raise ValueError("Ordinary inputs must be non-empty variable names.")
        self._ordinary_names = frozenset(ordinary)
        self._ordinary: dict[str, str] = {}
        names = self._ordinary_names.union(*(row.keys() for row in self._rows.values()))
        self.inputs: dict[str, Literal["ordinary", "control"]] = {
            name: "ordinary" if name in self._ordinary_names else "control"
            for name in sorted(names)
        }
        self._controls = tuple(name for name, kind in self.inputs.items() if kind == "control")
        self.entries: tuple[tuple[tuple[str, ...], JsonObject], ...] = ()
        # The baseline vector comes first because it needs no transition.
        self.visits: tuple[tuple[tuple[str, ...], JsonObject], ...] = ()
        self.runtime_id: str | None = None
        self.document_etag = ""
        self._owners: dict[str, _Owner] = {}
        self._plan = OverridePlan({})
        self._baseline: JsonObject = {}
        # The value each recorded control held in Python, and showed, at the baseline.
        self._origin: JsonObject = {}
        self._shown: JsonObject = {}
        self._held: dict[str, _Held] = {}
        self._phase: _Phase = "settled"

    def _cells_changed(self) -> bool:
        return any(
            owner.pending is not None or owner.etag != owner.cell["etag"]
            for owner in self._owners.values()
        )

    @property
    def _touched(self) -> bool:
        """Whether restoration has an input to return or a change to report."""
        return (
            self._phase != "settled"
            or any(
                held.kind != "baseline" and not (held.kind == "foreign" and not held.conflict)
                for held in self._held.values()
            )
            or self._cells_changed()
        )

    def _shift(self, event: _Event) -> None:
        self._phase = _NEXT[event]

    def _observe(
        self,
        bindings: Mapping[str, Control],
        values: JsonObject,
        pythons: Mapping[str, JsonValue | _Unknown],
        revisions: Mapping[str, int],
    ) -> set[str]:
        """Attribute each change since the last read, and return replacements by others."""
        replaced: set[str] = set()
        for name, last in tuple(self._held.items()):
            current, value, revision = bindings.get(name), values.get(name), revisions.get(name)
            if last.kind == "unconfirmed" or _same(last, current, value, revision):
                continue
            python = pythons.get(name)
            recreated = (
                current is None
                or last.control is None
                or _instance(current) != _instance(last.control)
            )
            changed = last.conflict or last.kind in ("written", "rebound")
            if not recreated or self._phase == "settled":
                if recreated:
                    replaced.add(name)
                self._held[name] = _Held("foreign", current, value, python, changed, revision)
            elif (self._phase == "restoring" and last.kind == "foreign") or (
                current is not None and current.revision.update > 0
            ):
                # Recorder work replaced another client's value, or another
                # client wrote the instance the recorder's work created.
                self._held[name] = _Held("foreign", current, value, python, True, revision)
            else:
                # The read cannot tell this recreation from one by another client
                # between the host accepting the recorder's work and this read.
                self._held[name] = _Held("rebound", current, value, python, revision=revision)
        self._shift("read")
        return replaced

    def _submitted(self, names: Iterable[str], event: _Event) -> None:
        for name in names:
            self._held[name] = _Held("unconfirmed", None, None, _UNKNOWN)
        self._shift(event)

    def _confirmed(self, confirmed: InputSnapshot) -> None:
        for name, control in confirmed.controls.items():
            value = confirmed.values[name]
            self._held[name] = _Held(
                "written",
                control,
                value,
                confirmed.held.get(name, value),
                revision=confirmed.revisions.get(name),
            )

    @property
    def _inputs(self) -> InputDriver:
        inputs = self.drivers.inputs
        assert inputs is not None
        return inputs

    @property
    def _values(self) -> ValueReader:
        values = self.drivers.values
        assert values is not None
        return values

    @property
    def _overrides(self) -> SourceOverrideDriver:
        overrides = self.drivers.overrides
        assert overrides is not None
        return overrides

    async def _input_state(self, names: Collection[str] | None) -> InputSnapshot:
        state = await self._inputs.read_state(self.notebook, names=names)
        if state.runtime_id is not None and state.runtime_id != self.runtime_id:
            raise HostError("runtime-changed", "The notebook runtime changed during recording.")
        return state

    async def _read(
        self,
    ) -> tuple[dict[str, Control], JsonObject, dict[str, JsonValue | _Unknown], Mapping[str, int]]:
        """Read the bindings, frontend values, Python values, and write counters of the controls.

        A name that no longer holds a control, as when its cell failed, has no binding.
        """
        if not self._held:
            return {}, {}, {}, {}
        state = await self._input_state(tuple(self._held))
        bindings = dict(state.controls)
        shown = {name: state.values[name] for name in bindings}
        # Python changes the value of a control only with a new revision.
        pythons = {
            name: self._held[name].python
            if self._held[name].control == control
            else _python(state, name)
            for name, control in bindings.items()
        }
        return bindings, shown, pythons, state.revisions

    async def _ordinary_values(self, snapshot: tuple[HostEvent, ...]) -> JsonObject:
        variables: dict[str, list[dict[str, Any]]] = {}
        for item in _records(snapshot, "variable").values():
            variables.setdefault(item["name"], []).append(item)
        cells = _records(snapshot, "cell")
        executions = _records(snapshot, "execution")
        values: JsonObject = {}
        for name in sorted(self._ordinary_names):
            rows = variables.get(name, ())
            if len(rows) != 1:
                raise HostError(
                    "invalid-input", f"Ordinary input {name!r} needs one live variable binding."
                )
            variable = rows[0]
            owner = executions.get(variable["execution_id"])
            cell = cells.get(owner["cell_id"]) if owner is not None else None
            if (
                owner is None
                or cell is None
                or owner["runtime_id"] != self.runtime_id
                or owner["code_fingerprint"] != cell["code_fingerprint"]
                or owner["state"]["status"] != "completed"
                or owner["state"]["outcome"]["kind"] != "succeeded"
            ):
                raise HostError(
                    "invalid-input",
                    f"The defining cell for {name!r} must have succeeded at its current source.",
                )
            if self._ordinary.setdefault(name, cell["id"]) != cell["id"]:
                raise HostError("conflict", f"The defining cell for {name!r} changed.")
            read = await self._values.read(
                self.notebook, variable["id"], variable_name=name, accept=("application/json",)
            )
            if (read.revision.execution_id, read.revision.update) != (
                variable["revision"]["execution_id"],
                variable["revision"]["update"],
            ):
                raise HostError("conflict", f"Input {name!r} changed during the read.")
            media = read.content
            if media.mimetype != "application/json":
                raise HostError("invalid-input", f"Input {name!r} must have a portable JSON value.")
            data = (
                await self._values.read_media(self.notebook, media)
                if isinstance(media, MediaHandle)
                else media.data
            )
            values[name] = portable_json_value(decode_json(data, name), name)
        return values

    def _require_private_copy(self) -> None:
        if not self.host.owns(self.notebook):
            raise HostError("forbidden", "Ordinary input overrides require an owned notebook copy.")

    async def _require_controls(self, controls: Mapping[str, Control]) -> None:
        missing = [name for name in self._controls if name not in controls]
        if not missing:
            return
        snapshot = await self.host.snapshot(self.notebook, kinds=("variable",))
        defined = {row["name"] for row in _records(snapshot, "variable").values()}
        name = min(missing)
        if name not in defined:
            raise HostError("not-found", f"No variable named {name!r} in the notebook.")
        raise HostError("invalid-control", f"{name!r} does not hold a recordable control.")

    def _tracks_widgets(self) -> bool:
        return bool(self.inputs) and _usable(self.drivers.inputs)

    async def prepare(self, drivers: HostDrivers | None, *, restore: bool) -> None:
        """Bind the drivers, check the inputs they serve, and read the baseline.

        Without `drivers`, the notebook's adapters resolve them.
        """
        if self._ordinary_names:
            self._require_private_copy()
        self.drivers = (
            await resolve_drivers(self.host, self.notebook) if drivers is None else drivers
        )
        if self._ordinary_names:
            await self.host.require(self.notebook, ("notebook.edit", "runtime.run"))
            require_driver(self.drivers.overrides, "override ordinary inputs")
            require_driver(self.drivers.values, "read ordinary input values")
        if self._controls:
            require_driver(self.drivers.inputs, "set input controls")
        extra_kinds = tuple(self._overrides.snapshot_kinds) if self._ordinary_names else ()
        kinds = (
            tuple(
                dict.fromkeys(
                    ("document", "runtime", "cell", "execution", "variable", *extra_kinds)
                )
            )
            if self._ordinary_names
            else ("document", "runtime")
        )
        snapshot = await self.host.snapshot(self.notebook, kinds=kinds)
        self.document_etag = _document(snapshot)["etag"]
        self.runtime_id = _runtime(snapshot)
        if self.inputs and self.runtime_id is None:
            raise HostError("no-runtime", "Changing notebook inputs requires an active runtime.")
        ordinary_values = await self._ordinary_values(snapshot)
        if self._ordinary:
            self._plan = self._overrides.plan(snapshot, self._ordinary_names)
            cells = _records(snapshot, "cell")
            for cell_id, names in self._plan.cells.items():
                if any(self._ordinary.get(name) != cell_id for name in names):
                    raise HostError("conflict", f"The defining cell {cell_id!r} changed.")
                row = cells[cell_id]
                self._owners[cell_id] = _Owner(row, tuple(names), row["etag"])

        bindings: dict[str, Control] = {}
        if self._controls or (restore and self._tracks_widgets()):
            selected = dict.fromkeys(self._controls)
            if restore:
                # Restoration also covers the controls a state recreates without declaring.
                selected.update(dict.fromkeys((await self._input_state(None)).controls))
            state = await self._input_state(tuple(selected))
            await self._require_controls(state.controls)
            bindings = dict(state.controls)
            for name, control in bindings.items():
                shown = state.values[name]
                python = _python(state, name)
                if isinstance(python, _Unknown) and name not in self._controls:
                    # Restoration cannot return a control to a value it never knew.
                    continue
                python = _determined(name, python)
                revision = state.revisions.get(name)
                self._held[name] = _Held("baseline", control, shown, python, revision=revision)
                self._origin[name], self._shown[name] = python, shown
        self._baseline = portable_json_object(
            {**{name: self._origin[name] for name in self._controls}, **ordinary_values}
        )
        if self.inputs:
            after = await self.host.snapshot(
                self.notebook, kinds=("document", "runtime", "variable")
            )
            variables = _records(after, "variable")
            revision_pairs = {
                control.variable_id: {
                    "execution_id": control.revision.execution_id,
                    "update": control.revision.update,
                }
                for control in bindings.values()
            }
            revision_pairs.update(
                (row["id"], row["revision"])
                for row in _records(snapshot, "variable").values()
                if row["name"] in self._ordinary
            )
            if (
                _document(after)["etag"] != self.document_etag
                or _runtime(after) != self.runtime_id
                or any(
                    variables.get(var_id, {}).get("revision") != revision
                    for var_id, revision in revision_pairs.items()
                )
            ):
                raise HostError("conflict", "Notebook inputs changed while capturing the baseline.")
        vectors: dict[bytes, JsonObject] = {}
        aliases: dict[bytes, list[str]] = {}
        for name, row in self._rows.items():
            values = portable_json_object({**self._baseline, **row})
            key = canonical_bytes(values)
            vectors[key] = values
            aliases.setdefault(key, []).append(name)
        self.entries = tuple((tuple(names), vectors[key]) for key, names in aliases.items())
        baseline = canonical_bytes(self._baseline)
        self.visits = tuple(
            sorted(self.entries, key=lambda entry: canonical_bytes(entry[1]) != baseline)
        )

    async def _edit(
        self,
        values: JsonObject,
        *,
        restoring: bool,
        rerun: bool = False,
        keys: tuple[str, str] | None = None,
    ) -> bool:
        snapshot = await self.host.snapshot(self.notebook, kinds=("document", "runtime", "cell"))
        if _runtime(snapshot) != self.runtime_id:
            raise HostError("runtime-changed", "The notebook runtime changed before a state edit.")
        if not restoring and _document(snapshot)["etag"] != self.document_etag:
            raise HostError("conflict", "The notebook document changed during recording.")
        cells = _records(snapshot, "cell")
        changes: list[dict[str, Any]] = []
        override = not restoring and canonical_bytes(values) != canonical_bytes(self._baseline)
        for cell_id, owner in self._owners.items():
            row = cells.get(cell_id)
            if row is None or (
                (row["etag"] != owner.etag and (not restoring or row["code"] != owner.pending))
                or row["config"] != owner.cell["config"]
                or row["name"] != owner.cell["name"]
            ):
                raise HostError("conflict", f"Cell {cell_id!r} changed outside the state edit.")
            if row["etag"] != owner.etag:
                # The edit whose response was lost landed. Its revision is the recorder's.
                owner.etag, owner.pending = row["etag"], None
                self.document_etag = _document(snapshot)["etag"]
            code = owner.cell["code"]
            if override:
                code = self._overrides.rewrite(code, cell_id, self._plan, values)
            if code != row["code"]:
                changes.append(
                    {
                        "kind": "replace_cell",
                        "base_etag": row["etag"],
                        "cell": {
                            "id": cell_id,
                            "name": row["name"],
                            "config": row["config"],
                            "code": code,
                        },
                    }
                )
        if changes:
            self._require_private_copy()
            for change in changes:
                cell = change["cell"]
                self._owners[cell["id"]].pending = cell["code"]
            # Finish acceptance so cleanup knows which revision to restore.
            with anyio.CancelScope(shield=True):
                try:
                    edited = await self.host.edit(
                        self.notebook, changes, key=keys[0] if keys else None
                    )
                except HostError as error:
                    if error.status is not None and error.status < 500:
                        # The host rejected the edit, so no cell holds the pending code.
                        for change in changes:
                            self._owners[change["cell"]["id"]].pending = None
                    raise
            self.document_etag = edited["document"]["etag"]
            selected = []
            expected_cells = {cell_id: row["etag"] for cell_id, row in cells.items()}
            for change in changes:
                cell = change["cell"]
                owner = self._owners[cell["id"]]
                owner.etag = edited["cells"][cell["id"]]["etag"]
                owner.pending = None
                expected_cells[cell["id"]] = owner.etag
                selected.append({"id": cell["id"], "etag": owner.etag})
            # Cell etags fence the edited owners. An unrelated edit can advance the
            # document in the same interval and must not enter this recording.
            current = await self.host.snapshot(self.notebook, kinds=("document", "runtime", "cell"))
            before_document = _document(snapshot)
            after_document = _document(current)
            if (
                _runtime(current) != self.runtime_id
                or after_document["etag"] != self.document_etag
                or before_document["order_etag"] != after_document["order_etag"]
                or before_document["app_config_etag"] != after_document["app_config_etag"]
                or {cid: row["etag"] for cid, row in _records(current, "cell").items()}
                != expected_cells
            ):
                raise HostError("conflict", "The notebook changed while editing ordinary inputs.")
        elif rerun:
            # An earlier attempt can have edited the cells without running them.
            selected = [{"id": cell_id, "etag": cells[cell_id]["etag"]} for cell_id in self._owners]
        else:
            return False
        event: _Event = "restore" if restoring else "move"
        try:
            run = await self.host.run(self.notebook, selected, key=keys[1] if keys else None)
        except HostError as error:
            if error.status is None or error.status >= 500:
                self._shift(event)
            raise
        self._shift(event)
        if not restoring:
            # Restoration keeps the failed state's run in the operation snapshot.
            self.export.host(runtime_id=run.get("runtime_id"), run_id=run.get("id"))
        try:
            if run.get("runtime_id") != self.runtime_id:
                raise HostError(
                    "runtime-changed", "The notebook runtime changed before the state run."
                )
            completed = await self.host.follow_run(self.notebook, run["id"])
        except BaseException as primary:
            if restoring:
                # A retry with the same key follows this run instead of starting another.
                raise
            with anyio.CancelScope(shield=True):
                try:
                    await self.host.cancel(self.notebook, run["id"])
                except Exception as failure:
                    record_cleanup_failure(primary, "state run cancellation", failure)
            raise
        if completed["state"]["outcome"]["kind"] != "succeeded":
            raise HostError("run-failed", "The notebook failed while applying ordinary inputs.")
        return True

    async def move(self, values: JsonObject) -> dict[str, Control]:
        if self._owners:
            # A control replaced or edited before the state run belongs to another client.
            _refuse(self._observe(*await self._read()), self._controls, self._held)
            await self._edit(values, restoring=False)
        elif self._controls:
            snapshot = await self.host.snapshot(self.notebook, kinds=("document", "runtime"))
            if (
                _runtime(snapshot) != self.runtime_id
                or _document(snapshot)["etag"] != self.document_etag
            ):
                raise HostError("conflict", "The notebook changed before applying a control state.")
        bindings = await self._move_controls(values)
        if self._owners:
            await self._check_ordinary(values)
        return bindings

    async def _check_ordinary(self, values: JsonObject) -> None:
        snapshot = await self.host.snapshot(
            self.notebook, kinds=("document", "runtime", "cell", "variable", "execution")
        )
        if (
            _runtime(snapshot) != self.runtime_id
            or _document(snapshot)["etag"] != self.document_etag
        ):
            raise HostError("conflict", "The notebook changed while applying the state.")
        for name, actual in (await self._ordinary_values(snapshot)).items():
            if canonical_bytes(actual) != canonical_bytes(values[name]):
                raise HostError(
                    "conflict", f"Ordinary input {name!r} differs from its requested value."
                )

    def _targets(
        self, values: Mapping[str, JsonValue], names: Iterable[str], shown: JsonObject
    ) -> dict[str, JsonValue]:
        """Choose writes that give each control its value in Python.

        A control also gets a write when its frontend shows a value other than
        its target or its `shown` value.
        """
        targets: dict[str, JsonValue] = {}
        for name in names:
            held, value = self._held[name], values[name]
            assert held.control is not None
            python = held.python
            if (
                isinstance(python, _Unknown)
                or _differs(python, value)
                or (_differs(held.value, value) and _differs(held.value, shown.get(name, value)))
            ):
                targets[name] = value
        return targets

    async def _write(self, targets: dict[str, JsonValue], event: _Event) -> None:
        previous = {name: self._held[name] for name in targets}
        previous_phase = self._phase
        controls: dict[str, Control] = {}
        for name, held in previous.items():
            assert held.control is not None
            controls[name] = held.control
        expected = InputSnapshot(
            controls=controls,
            values={name: held.value for name, held in previous.items()},
            runtime_id=self.runtime_id,
            revisions={
                name: held.revision for name, held in previous.items() if held.revision is not None
            },
            held={
                name: held.python
                for name, held in previous.items()
                if not isinstance(held.python, _Unknown)
            },
        )
        try:
            confirmed = await self._inputs.set_values(
                self.notebook,
                targets,
                expected=expected,
                key=self.host.new_key(),
                submitted=lambda: self._submitted(targets, event),
            )
        except HostError as error:
            if error.code == "conflict" and self._inputs.atomic_cas:
                # The host refused the stale write as a whole, so the author's
                # edit stands and the next read attributes it.
                self._held.update(previous)
                self._phase = previous_phase
            raise
        self._confirmed(confirmed)

    async def _move_controls(self, values: JsonObject) -> dict[str, Control]:
        for attempt in range(len(self._controls) + 1):
            bindings, shown, pythons, revisions = await self._read()
            _refuse(self._observe(bindings, shown, pythons, revisions), self._controls, self._held)
            _require(bindings, self._controls)
            targets = self._targets(values, self._controls, {})
            if not targets:
                return {name: bindings[name] for name in self._controls}
            # After the first write, only controls that write recreated may differ.
            if attempt == len(self._controls) or (
                attempt and any(self._held[name].kind != "rebound" for name in targets)
            ):
                break
            await self._write(targets, "move")
        raise HostError("conflict", "The requested controls did not settle at one input vector.")

    async def restore(self) -> None:
        attempts = _Attempts()

        async def observe() -> None:
            self._observe(*await self._read())

        cells_restored = not self._cells_changed()
        if not cells_restored:
            # Classify the controls before a cell restore can recreate them.
            observed = await attempts.run(observe) is None or (
                not attempts.stopped and await attempts.run(observe) is None
            )
            keys = (self.host.new_key(), self.host.new_key())
            for rerun in (False, True) if observed else ():
                error = await attempts.run(partial(self._restore_cells, keys, rerun))
                cells_restored = error is None
                if cells_restored or attempts.stopped or not _failed_request(error):
                    break
        for _ in range(len(self._held) + 2):
            if attempts.stopped or await attempts.run(observe) is not None:
                continue
            # Restoring a written control can rerun the cells that build the
            # rebound ones, so those are written only after the others settle.
            for kind in ("written", "rebound"):
                owned = [
                    name
                    for name, held in self._held.items()
                    if held.kind == kind and held.control is not None
                ]
                targets = self._targets(self._origin, owned, self._shown)
                if targets:
                    break
            if not targets:
                break
            await attempts.run(partial(self._write, targets, "restore"))
        self._report(attempts, cells_restored)

    async def _restore_cells(self, keys: tuple[str, str], rerun: bool) -> None:
        # The same keys let the host answer a retried edit or run with the
        # request that already landed instead of applying it again.
        await self._edit(self._baseline, restoring=True, rerun=rerun, keys=keys)
        await self._check_ordinary(self._baseline)

    def _report(self, attempts: _Attempts, cells_restored: bool) -> None:
        """Raise an error that names each input restoration left and why."""
        host = "the host failed" if attempts.stopped else "it did not settle"
        left: dict[str, str] = {}
        for name, held in self._held.items():
            if held.kind == "unconfirmed":
                left[name] = "its last write is unconfirmed"
            elif held.kind == "foreign" and held.conflict:
                left[name] = "another client changed it"
            elif held.kind in ("written", "rebound") and held.control is None:
                left[name] = "it is undefined"
            elif held.kind in ("written", "rebound") and self._targets(
                self._origin, (name,), self._shown
            ):
                left[name] = host
            elif self._phase != "settled":
                # Recorder work after the last read can have recreated any control.
                left[name] = "the host failed before restoration read it"
        if not cells_restored:
            cell = next(
                (
                    error
                    for error in reversed(attempts.failures)
                    if isinstance(error, HostError) and error.code == "conflict"
                ),
                None,
            )
            reason = "another client changed its defining cell" if cell else host
            for owner in self._owners.values():
                left.update(dict.fromkeys(owner.names, reason))
        failures = list(attempts.failures)
        if left:
            conflict = any(
                "another client" in reason or "unconfirmed" in reason for reason in left.values()
            )
            first = failures[0] if failures else None
            code = first.code if not conflict and isinstance(first, HostError) else "conflict"
            names = ", ".join(f"{name!r} ({reason})" for name, reason in sorted(left.items()))
            failures.insert(0, HostError(code, f"Restoration left {names} away from the baseline."))
        if failures:
            primary = failures[0]
            for failure in failures[1:]:
                record_cleanup_failure(primary, f"restore inputs: {failure}", failure)
            raise primary


class _Attempts:
    """Run restoration steps until two consecutive host requests fail."""

    def __init__(self) -> None:
        self.failures: list[Exception] = []
        self.streak = 0

    @property
    def stopped(self) -> bool:
        return self.streak >= 2

    async def run(self, operation: Callable[[], Awaitable[object]]) -> Exception | None:
        try:
            await operation()
        except Exception as error:
            self.failures.append(error)
            self.streak = self.streak + 1 if _failed_request(error) else 0
            return error
        self.streak = 0
        return None


def _failed_request(error: Exception) -> bool:
    """Whether a host request failed, as opposed to a check of what the host returned."""
    return isinstance(error, HostError) and (
        error.status is not None or error.code in ("connection-failed", "timeout", "closed")
    )


def _refuse(replaced: set[str], names: Iterable[str], held: Mapping[str, _Held]) -> None:
    if replaced.intersection(names):
        raise HostError("conflict", "A control was replaced between recorded states.")
    for name in names:
        record = held.get(name)
        if record is not None and record.kind == "foreign":
            raise HostError("conflict", f"Control {name!r} was changed by another client.")


def _require(bindings: Mapping[str, Control], names: Iterable[str]) -> None:
    if not bindings.keys() >= set(names):
        raise HostError("invalid-control", "A declared control is missing in this state.")


@asynccontextmanager
async def drive_states(
    host: HostClient,
    notebook_id: str,
    states: StateSpace | None,
    *,
    ordinary: Collection[str],
    drivers: HostDrivers | None = None,
    restore: bool = True,
    export: Export = DETACHED,
) -> AsyncGenerator[StateDriver, None]:
    driver = StateDriver(host, notebook_id, states, ordinary, export)
    await driver.prepare(drivers, restore=restore)
    primary = None
    try:
        yield driver
    except BaseException as error:
        primary = error
        raise
    finally:
        if not driver._touched:
            export.restoration("not_needed")
        elif not restore:
            export.restoration("skipped")
        else:
            export.phase("restore")
            try:
                with anyio.CancelScope(shield=True):
                    await driver.restore()
            except BaseException as failure:
                conflict = isinstance(failure, HostError) and failure.code == "conflict"
                export.restoration("conflict" if conflict else "failed")
                if primary is None:
                    raise
                record_cleanup_failure(primary, f"restore notebook input state: {failure}", failure)
            else:
                export.restoration("restored")


def _domain(control: Control, limit: int) -> list[JsonValue]:
    domain = control.domain
    if domain is None:
        return []
    if domain["kind"] == "options":
        options = domain["values"]
        if not isinstance(options, list):
            raise HostError("invalid-control", f"Control {control.name!r} has invalid options.")
        if len(options) <= limit:
            return options
    elif domain["kind"] == "range":
        start, stop, step = (Fraction(str(domain[key])) for key in ("start", "stop", "step"))
        if step <= 0 or start > stop:
            raise HostError("invalid-control", f"Control {control.name!r} has an invalid range.")
        count = (stop - start) // step + 1
        if count <= limit:
            result: list[JsonValue] = []
            for i in range(count):
                value = start + i * step
                result.append(int(value) if value.denominator == 1 else float(value))
            return result
    else:
        return []
    raise HostError("too-many-states", f"The domain of {control.name!r} exceeds the state limit.")


async def discover_states(
    host: HostClient,
    notebook_id: str,
    *,
    names: Iterable[str] | None = None,
    max_states: int = MAX_STATES,
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
) -> StateSpace:
    """Build a finite matrix of frontend control values using the current state as default.

    The resolved input driver, as `resolve_drivers` chooses it from
    `adapters` and `drivers`, discovers the controls and their values.
    """
    if type(max_states) is not int or not 1 <= max_states <= MAX_STATES:
        raise ValueError(f"max_states must be an integer between 1 and {MAX_STATES}.")
    selected = None if names is None else tuple(dict.fromkeys(names))
    resolved = await resolve_drivers(host, notebook_id, adapters=adapters, drivers=drivers)
    inputs = require_driver(resolved.inputs, "discover input controls")
    held = await inputs.read_state(notebook_id, names=selected)
    snapshot = await host.snapshot(notebook_id, kinds=("runtime", "variable"))
    variables = _records(snapshot, "variable")
    if held.runtime_id is not None and _runtime(snapshot) != held.runtime_id:
        raise HostError("runtime-changed", "The runtime changed during control discovery.")
    if selected is not None:
        missing = sorted(set(selected) - held.controls.keys())
        if missing:
            defined = {row["name"] for row in variables.values()}
            if missing[0] not in defined:
                raise HostError("not-found", f"No variable named {missing[0]!r} in the notebook.")
            raise HostError(
                "invalid-control", f"{missing[0]!r} does not hold a recordable control."
            )
    matrix: dict[str, list[JsonValue]] = {}
    baseline: JsonObject = {}
    default_index: int | None = 0
    total = 1
    for control in sorted(held.controls.values(), key=lambda control: control.name):
        row = variables.get(control.variable_id)
        if row is None or row.get("revision") != {
            "execution_id": control.revision.execution_id,
            "update": control.revision.update,
        }:
            raise HostError("conflict", f"Control {control.name!r} changed during discovery.")
        domain = _domain(control, max_states // total)
        if not domain:
            if names is not None:
                raise HostError(
                    "invalid-control", f"Control {control.name!r} needs a finite domain."
                )
            continue
        python = _python(held, control.name)
        if isinstance(python, _Unknown) and names is None:
            # A state space cannot start from a value the host does not reveal.
            continue
        value = _determined(control.name, python)
        total *= len(domain)
        baseline[control.name] = value
        matrix[control.name] = domain
        if default_index is not None:
            key = canonical_bytes(value)
            position = next(
                (i for i, item in enumerate(domain) if canonical_bytes(item) == key), None
            )
            default_index = default_index * len(domain) + position if position is not None else None
    if not matrix:
        return StateSpace(default_state="default", states={"default": {}})
    if default_index is None:
        if total + 1 > max_states:
            raise HostError(
                "too-many-states", "Including the current state exceeds the state limit."
            )
        return StateSpace(default_state="default", states={"default": baseline}, matrix=matrix)
    return StateSpace(default_state=f"matrix-{default_index:06d}", matrix=matrix)
