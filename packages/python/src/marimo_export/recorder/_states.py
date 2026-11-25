"""Apply named notebook input vectors and restore the captured baseline."""

from __future__ import annotations

import keyword
from collections.abc import AsyncIterator, Collection, Iterable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from fractions import Fraction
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
from marimo_export._overrides import final_expression_bindings, ordinary_cell_code
from marimo_export.host import Control, HostClient, HostError, HostEvent, MediaHandle
from marimo_export.spec import StateSpace


@dataclass(slots=True)
class _Owner:
    cell: dict[str, Any]
    names: tuple[str, ...]
    etag: str
    pending: str | None = None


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
    def __init__(
        self,
        host: HostClient,
        notebook: str,
        states: StateSpace | None,
        ordinary: Collection[str],
    ) -> None:
        self.host = host
        self.notebook = notebook
        self.default = states.default_state if states is not None else "default"
        self._rows = states.states if states is not None else {"default": {}}
        if isinstance(ordinary, (str, Mapping)) or not isinstance(ordinary, Collection):
            raise TypeError("ordinary must be a collection of variable names.")
        if any(
            not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name)
            for name in ordinary
        ):
            raise ValueError("Ordinary inputs must be Python variable names.")
        self._ordinary_names = frozenset(ordinary)
        self._ordinary: dict[str, str] = {}
        names = self._ordinary_names.union(*(row.keys() for row in self._rows.values()))
        self.inputs: dict[str, Literal["ordinary", "control"]] = {
            name: "ordinary" if name in self._ordinary_names else "control"
            for name in sorted(names)
        }
        self._controls = tuple(name for name, kind in self.inputs.items() if kind == "control")
        self.entries: tuple[tuple[tuple[str, ...], JsonObject], ...] = ()
        self.runtime_id: str | None = None
        self.document_etag = ""
        self._owners: dict[str, _Owner] = {}
        self._baseline: JsonObject = {}
        self._bindings: dict[str, Control] = {}
        self._touched = False
        self._writes: dict[str, tuple[Control, JsonValue] | None] = {}

    async def _control_values(
        self, names: tuple[str, ...] | None = None
    ) -> tuple[dict[str, Control], JsonObject]:
        names = self._controls if names is None else names
        if not names:
            return {}, {}
        controls = await self.host.widgets.discover(self.notebook, names)
        state = await self.host.widgets.read(self.notebook)
        if state.runtime_id != self.runtime_id:
            raise HostError("runtime-changed", "The notebook runtime changed during recording.")
        bindings = {control.name: control for control in controls}
        if set(bindings) != set(names):
            raise HostError("invalid-control", "A declared control is missing in this state.")
        return bindings, {
            control.name: state.values.get(control.object_id, control.initial)
            for control in controls
        }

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
            read = await self.host.read_value(
                self.notebook, variable["id"], accept=("application/json",)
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
                await self.host.read_media(self.notebook, media)
                if isinstance(media, MediaHandle)
                else media.data
            )
            values[name] = portable_json_value(decode_json(data, name), name)
        return values

    def _require_private_copy(self) -> None:
        if not self.host.owns(self.notebook):
            raise HostError("forbidden", "Ordinary input overrides require an owned notebook copy.")

    async def prepare(self) -> None:
        operations: set[str] = set()
        if self._ordinary_names:
            self._require_private_copy()
            operations.update(("notebook.edit", "runtime.run", "studio.variable.read"))
        if self._controls:
            operations.update(("studio.widget.read", "studio.widget.send", "studio.variable.read"))
        if operations:
            await self.host.require(self.notebook, operations)
        kinds = (
            ("document", "runtime", "cell", "execution", "variable")
            if self._ordinary_names
            else ("document", "runtime")
        )
        snapshot = await self.host.snapshot(self.notebook, kinds=kinds)
        self.document_etag = _document(snapshot)["etag"]
        self.runtime_id = _runtime(snapshot)
        if self.inputs and self.runtime_id is None:
            raise HostError("no-runtime", "Changing notebook inputs requires an active runtime.")
        ordinary_values = await self._ordinary_values(snapshot)
        cells = _records(snapshot, "cell")
        for cell_id in set(self._ordinary.values()):
            row = cells.get(cell_id)
            if row is None or not isinstance(row.get("code"), str):
                raise HostError(
                    "invalid-input",
                    f"Cell {cell_id!r} needs visible Python source for an ordinary override.",
                )
            names = tuple(name for name, owner in self._ordinary.items() if owner == cell_id)
            if final_expression_bindings(row["code"]).intersection(names):
                raise HostError(
                    "invalid-input",
                    f"The final expression in {cell_id!r} assigns an overridden name.",
                )
            self._owners[cell_id] = _Owner(row, names, row["etag"])

        bindings, controls = await self._control_values()
        self._bindings = bindings
        self._baseline = portable_json_object({**controls, **ordinary_values})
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

    async def _edit(self, values: JsonObject, *, restoring: bool) -> bool:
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
            code = owner.cell["code"]
            if override:
                code = ordinary_cell_code(code, owner.names, values)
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
        if not changes:
            return False

        self._require_private_copy()
        self._touched = True
        for change in changes:
            cell = change["cell"]
            self._owners[cell["id"]].pending = cell["code"]
        # Finish acceptance so cleanup knows which revision to restore.
        with anyio.CancelScope(shield=True):
            edited = await self.host.edit(self.notebook, changes)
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
        with anyio.CancelScope(shield=True):
            run = await self.host.run(self.notebook, selected)
        try:
            if run.get("runtime_id") != self.runtime_id:
                raise HostError(
                    "runtime-changed", "The notebook runtime changed before the state run."
                )
            completed = await self.host.follow_run(self.notebook, run["id"])
        except BaseException as primary:
            with anyio.CancelScope(shield=True):
                try:
                    await self.host.cancel(self.notebook, run["id"])
                except Exception as failure:
                    record_cleanup_failure(primary, "state run cancellation", failure)
            raise
        if completed["state"]["outcome"]["kind"] != "succeeded":
            raise HostError("run-failed", "The notebook failed while applying ordinary inputs.")
        return True

    async def move(self, values: JsonObject, *, restoring: bool = False) -> dict[str, Control]:
        may_rebind = False
        if self._owners:
            may_rebind = await self._edit(values, restoring=restoring)
        elif self._controls:
            snapshot = await self.host.snapshot(self.notebook, kinds=("document", "runtime"))
            if (
                _runtime(snapshot) != self.runtime_id
                or _document(snapshot)["etag"] != self.document_etag
            ):
                raise HostError("conflict", "The notebook changed before applying a control state.")
        bindings = await self._move_controls(values, may_rebind=may_rebind)
        if self._owners:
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
        return bindings

    async def _move_controls(self, values: JsonObject, *, may_rebind: bool) -> dict[str, Control]:
        previous = self._bindings
        for attempt in range(len(self._controls) + 1):
            bindings, held = await self._control_values()
            # An owner rerun can reuse the frontend object ID. Its retained
            # value can then describe the prior instance while the new Python
            # control holds its constructor value.
            rebound = {
                name
                for name, binding in bindings.items()
                if (binding.variable_id, binding.object_id, binding.revision.execution_id)
                != (
                    previous[name].variable_id,
                    previous[name].object_id,
                    previous[name].revision.execution_id,
                )
            }
            if rebound and not may_rebind:
                raise HostError("conflict", "A control was replaced between recorded states.")
            reapply = frozenset(
                name
                for name in rebound
                if canonical_bytes(values[name]) != canonical_bytes(bindings[name].initial)
            )
            changed = {
                name: values[name]
                for name in self._controls
                if name in reapply or canonical_bytes(values[name]) != canonical_bytes(held[name])
            }
            if not changed:
                self._bindings = bindings
                return bindings
            if (attempt and not changed.keys() <= rebound) or attempt == len(self._controls):
                break
            self._touched = True
            expected = {name: (bindings[name], held[name]) for name in changed}
            # A transport failure can leave a submitted write pending. Restore a
            # control only after the host has identified the revision we wrote.
            self._writes.update(dict.fromkeys(changed))
            state, confirmed = await self.host.widgets._apply(
                self.notebook,
                changed,
                key=self.host.new_key(),
                expected=expected,
                runtime_id=self.runtime_id,
                reapply=reapply,
            )
            for name, control in confirmed.items():
                self._writes[name] = (control, state.values.get(control.object_id, control.initial))
            previous = bindings | confirmed
            may_rebind = True
        raise HostError("conflict", "The requested controls did not settle at one input vector.")

    async def restore(self) -> None:
        if self._owners:
            # Restoring authored ordinary definitions on an owned copy can
            # recreate the controls those cells construct.
            await self.move(self._baseline, restoring=True)
            return
        failures: list[Exception] = []
        for name, expected in self._writes.items():
            if expected is None:
                failures.append(
                    HostError("conflict", f"The last write to {name!r} is unconfirmed.")
                )
                continue
            try:
                await self.host.widgets._apply(
                    self.notebook,
                    {name: self._baseline[name]},
                    key=self.host.new_key(),
                    expected={name: expected},
                    runtime_id=self.runtime_id,
                )
            except Exception as error:
                failures.append(error)
        if failures:
            primary = failures[0]
            for failure in failures[1:]:
                record_cleanup_failure(primary, "restore remaining controls", failure)
            raise primary


@asynccontextmanager
async def drive_states(
    host: HostClient,
    notebook_id: str,
    states: StateSpace | None,
    *,
    ordinary: Collection[str],
) -> AsyncIterator[StateDriver]:
    driver = StateDriver(host, notebook_id, states, ordinary)
    await driver.prepare()
    primary = None
    try:
        yield driver
    except BaseException as error:
        primary = error
        raise
    finally:
        if driver._touched:
            try:
                with anyio.CancelScope(shield=True):
                    await driver.restore()
            except BaseException as failure:
                if primary is None:
                    raise
                record_cleanup_failure(primary, "restore notebook input state", failure)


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
) -> StateSpace:
    """Build a finite matrix of frontend control values using the current state as default."""
    if type(max_states) is not int or not 1 <= max_states <= MAX_STATES:
        raise ValueError(f"max_states must be an integer between 1 and {MAX_STATES}.")
    await host.require(notebook_id, ("studio.variable.read", "studio.widget.read"))
    controls = await host.widgets.discover(notebook_id, names)
    held = await host.widgets.read(notebook_id)
    snapshot = await host.snapshot(notebook_id, kinds=("runtime", "variable"))
    variables = _records(snapshot, "variable")
    if _runtime(snapshot) != held.runtime_id:
        raise HostError("runtime-changed", "The runtime changed during control discovery.")
    matrix: dict[str, list[JsonValue]] = {}
    baseline: JsonObject = {}
    default_index: int | None = 0
    total = 1
    for control in sorted(controls, key=lambda control: control.name):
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
        total *= len(domain)
        value = held.values.get(control.object_id, control.initial)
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
