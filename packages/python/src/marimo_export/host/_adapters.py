"""Negotiate how a client reads and changes a notebook beyond the core host protocol.

The host protocol runs notebooks, edits cells, and streams their records. An
adapter binds drivers for the four capabilities a recorder needs beyond it:

| Slot        | Driver                 | Capability                                    |
| ----------- | ---------------------- | --------------------------------------------- |
| `inputs`    | `InputDriver`          | Read and set the values of input controls.    |
| `overrides` | `SourceOverrideDriver` | Rewrite cell source to override an input.     |
| `values`    | `ValueReader`          | Read a variable's value in a media type.      |
| `resources` | `ResourceReader`       | Read files that notebook outputs reference.   |

`resolve_drivers` binds every candidate adapter and gives each slot to the
highest-priority adapter that claims it. The built-in `MarimoAdapter` has
priority 0 and binds marimo's native mechanisms on a marimo host. An adapter
closes a slot with a `ClosedDriver`, so a lower-priority adapter cannot serve
it another way: a `DeniedDriver` when the host offers the operation and the
notebook does not permit it, an `UnsupportedDriver` when the host has no
such capability.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Literal, NoReturn, Protocol, TypeVar, runtime_checkable

from marimo_export._json import JsonObject, JsonValue

from ._client import DEFAULT_MEDIA_BYTES, HostCapabilities, HostError, HostEvent
from ._controls import Control, WidgetState
from ._values import MediaHandle, Revision, ValueRead

if TYPE_CHECKING:
    from marimo_export.values import ReadSpec, Rules, Size, Transform

    from ._client import HostClient

ENTRY_POINT_GROUP = "marimo_export.experimental.adapters"

ReadFeature = Literal["pointer", "size"]
"""A part of a read beyond selecting a whole variable, as `check_reads` names it.

`pointer` selects inside the value with a JSON Pointer. `size` draws a
figure or chart at a display size.
"""


@dataclass(frozen=True, slots=True)
class InputSnapshot:
    """The controls a driver resolved, with the values they show and hold.

    `values` gives the value each control shows, keyed by name. `widgets` is
    the runtime's frontend widget state for a recording, or None when the
    host keeps none. `held` gives the value Python holds for each control in
    the same format, for the controls whose value the driver can determine.
    A host that changes a value in one place reports the same mapping in
    `values` and `held`. `revisions` gives each control's write counter.
    """

    controls: Mapping[str, Control]
    values: Mapping[str, JsonValue]
    widgets: WidgetState | None = None
    runtime_id: str | None = None
    revisions: Mapping[str, int] = field(default_factory=dict)
    held: Mapping[str, JsonValue] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class OverridePlan:
    """The cells that define overridden inputs, and data the driver needs to rewrite them.

    `cells` maps each defining cell ID to the input names it defines. `data`
    holds driver-specific details, such as the source ranges to replace.
    """

    cells: Mapping[str, tuple[str, ...]]
    data: JsonObject = field(default_factory=dict)


@runtime_checkable
class InputDriver(Protocol):
    """Read and set notebook input controls.

    `atomic_cas` is True when the host checks `expected` and applies a write
    in one step. A host without that check gets a client-side guard, and a
    change between the guard and the write is attributed after it.
    """

    @property
    def atomic_cas(self) -> bool: ...

    async def read_state(
        self,
        notebook_id: str,
        *,
        names: Collection[str] | None = None,
        snapshot: tuple[HostEvent, ...] | None = None,
    ) -> InputSnapshot:
        """Resolve named controls, or discover controls with finite domains.

        A named variable that holds no control is left out. `snapshot` can
        supply the notebook's current variable records.
        """
        ...

    async def set_values(
        self,
        notebook_id: str,
        values: Mapping[str, JsonValue],
        *,
        expected: InputSnapshot | None = None,
        key: str | None = None,
        submitted: Callable[[], None] | None = None,
    ) -> InputSnapshot:
        """Set named controls while each still has its `expected` binding and value.

        Raises `HostError` with code `conflict` when a control changed.
        `submitted` is called at most once, whenever the write may have
        reached the runtime. Returns the confirmed controls and values.
        """
        ...


@runtime_checkable
class SourceOverrideDriver(Protocol):
    """Rewrite the cells that define ordinary inputs to hold other values."""

    @property
    def snapshot_kinds(self) -> tuple[str, ...]:
        """Extra notebook event kinds needed in the snapshot passed to `plan`."""
        ...

    def plan(self, snapshot: tuple[HostEvent, ...], names: Collection[str]) -> OverridePlan: ...

    def rewrite(
        self, cell_code: str, cell_id: str, plan: OverridePlan, values: Mapping[str, JsonValue]
    ) -> str: ...


@runtime_checkable
class ValueReader(Protocol):
    """Read a variable in an accepted media type, stamped with its revision.

    `check` refuses reads the reader cannot serve before anything changes:
    the recorder passes every named read and the session rules before its
    first input write, and `read()` passes its one read. It raises
    `HostError`, such as `unsupported-operation` naming the read and the
    transform language, rules language, or `ReadFeature` it needs.
    `check_reads` implements the check for a reader that declares the
    languages and features it serves. `read` selects the variable and
    `pointer`, applies `transform`, and represents the result with `rules`
    ahead of the default rules. When `revision` is given, it binds the read to
    that variable revision: a reader that finds another one raises
    `HostError("conflict")` instead of returning the newer value.
    """

    def check(self, reads: Mapping[str, ReadSpec], rules: Sequence[Rules]) -> None: ...

    async def read(
        self,
        notebook_id: str,
        variable_id: str,
        *,
        variable_name: str | None = None,
        revision: Revision | None = None,
        pointer: str = "",
        transform: Transform | None = None,
        accept: Iterable[str] = (),
        size: Size | None = None,
        rules: Sequence[Rules] = (),
        max_bytes: int = DEFAULT_MEDIA_BYTES,
    ) -> ValueRead: ...

    async def read_media(
        self, notebook_id: str, handle: MediaHandle, *, max_bytes: int = DEFAULT_MEDIA_BYTES
    ) -> bytes: ...


@runtime_checkable
class ResourceReader(Protocol):
    """Find the files that notebook output references, and read them.

    `references` returns the paths in `data` of media type `mimetype` that
    `read_file` can read. `parent` is the path of the file `data` came from,
    for references relative to it. `read_file` returns a path's media type
    and bytes.
    """

    def references(
        self, data: bytes, mimetype: str, *, parent: str | None = None
    ) -> Iterable[str]: ...

    async def read_file(
        self,
        notebook_id: str | None,
        path: str,
        *,
        max_bytes: int = DEFAULT_MEDIA_BYTES,
        read_timeout: float | None = None,
    ) -> tuple[str, bytes]: ...


@dataclass(frozen=True, slots=True)
class HostDrivers:
    """The driver bound to each capability slot, or None when no adapter claims it."""

    inputs: InputDriver | None = None
    overrides: SourceOverrideDriver | None = None
    values: ValueReader | None = None
    resources: ResourceReader | None = None


_SLOTS = ("inputs", "overrides", "values", "resources")


class AdapterContext:
    """The notebook an adapter binds to, the host's grants for it, and what the host is.

    `snapshot` holds the host's catalog records. `marimo_version` is the
    marimo version the notebook's runtime reports, or None while no runtime
    reports one. `client.name` is the label of the host's discovery record, or
    None for a host configured by URL. A host named other than `marimo` is not
    a marimo host, whatever version its runtime reports.
    A bound driver can call `drivers()` to use the drivers chosen for the
    other slots, as when an input driver reads control values through the
    selected value reader.
    """

    __slots__ = (
        "_drivers",
        "capabilities",
        "client",
        "marimo_version",
        "notebook_id",
        "snapshot",
    )

    def __init__(
        self,
        client: HostClient,
        notebook_id: str,
        capabilities: HostCapabilities,
        snapshot: tuple[HostEvent, ...] = (),
        *,
        marimo_version: str | None = None,
    ) -> None:
        self.client = client
        self.notebook_id = notebook_id
        self.capabilities = capabilities
        self.snapshot = snapshot
        self.marimo_version = marimo_version
        self._drivers: HostDrivers | None = None

    def drivers(self) -> HostDrivers:
        """Return the resolved drivers. Bound drivers call this after binding completes."""
        if self._drivers is None:
            raise RuntimeError("Drivers are available after every adapter has bound.")
        return self._drivers

    def notebook(self) -> Mapping[str, object] | None:
        """Return the catalog record of the bound notebook, if the snapshot has one."""
        for event in self.snapshot:
            row = event.data.get("notebook") if event.kind == "notebook" else None
            if isinstance(row, dict) and row.get("id") == self.notebook_id:
                return row
        return None


@runtime_checkable
class HostAdapter(Protocol):
    """Bind drivers for the capability slots this adapter claims on one notebook.

    A higher `priority` wins a slot. `bind` returns None in each slot the
    adapter leaves to others.
    """

    @property
    def name(self) -> str: ...

    @property
    def priority(self) -> int: ...

    def bind(self, context: AdapterContext) -> HostDrivers: ...


def deny_operation(operation: str, detail: str | None = None) -> NoReturn:
    """Raise the `forbidden` error for an operation the notebook does not permit."""
    message = f"This notebook does not permit {operation}."
    raise HostError(
        "forbidden",
        message if detail is None else f"{message} {detail}",
        status=403,
    )


class ClosedDriver:
    """A driver that keeps its slot from lower-priority adapters and refuses every operation.

    One closed driver fits any slot. Its `check` refuses every read, and it
    finds no file references. `DeniedDriver` and `UnsupportedDriver` give its
    refusal.
    """

    atomic_cas = False
    snapshot_kinds: tuple[str, ...] = ()

    def __init__(self, operation: str, detail: str | None = None) -> None:
        self.operation = operation
        self.detail = detail

    def refuse(self) -> NoReturn:
        raise NotImplementedError

    async def read_state(
        self,
        notebook_id: str,
        *,
        names: Collection[str] | None = None,
        snapshot: tuple[HostEvent, ...] | None = None,
    ) -> InputSnapshot:
        self.refuse()

    async def set_values(
        self,
        notebook_id: str,
        values: Mapping[str, JsonValue],
        *,
        expected: InputSnapshot | None = None,
        key: str | None = None,
        submitted: Callable[[], None] | None = None,
    ) -> InputSnapshot:
        self.refuse()

    def plan(self, snapshot: tuple[HostEvent, ...], names: Collection[str]) -> OverridePlan:
        self.refuse()

    def rewrite(
        self, cell_code: str, cell_id: str, plan: OverridePlan, values: Mapping[str, JsonValue]
    ) -> str:
        self.refuse()

    def check(self, reads: Mapping[str, ReadSpec], rules: Sequence[Rules]) -> None:
        self.refuse()

    async def read(
        self,
        notebook_id: str,
        variable_id: str,
        *,
        variable_name: str | None = None,
        revision: Revision | None = None,
        pointer: str = "",
        transform: Transform | None = None,
        accept: Iterable[str] = (),
        size: Size | None = None,
        rules: Sequence[Rules] = (),
        max_bytes: int = DEFAULT_MEDIA_BYTES,
    ) -> ValueRead:
        self.refuse()

    async def read_media(
        self, notebook_id: str, handle: MediaHandle, *, max_bytes: int = DEFAULT_MEDIA_BYTES
    ) -> bytes:
        self.refuse()

    def references(
        self, data: bytes, mimetype: str, *, parent: str | None = None
    ) -> tuple[str, ...]:
        return ()

    async def read_file(
        self,
        notebook_id: str | None,
        path: str,
        *,
        max_bytes: int = DEFAULT_MEDIA_BYTES,
        read_timeout: float | None = None,
    ) -> tuple[str, bytes]:
        self.refuse()


class DeniedDriver(ClosedDriver):
    """Close a slot whose operation the host offers and the notebook does not permit.

    Each operation raises `HostError("forbidden")` with status 403.
    """

    def refuse(self) -> NoReturn:
        deny_operation(self.operation, self.detail)


class UnsupportedDriver(ClosedDriver):
    """Close a slot for a capability the host does not have.

    Each operation raises `HostError("unsupported-operation")` with status 501.
    """

    def refuse(self) -> NoReturn:
        message = f"This host does not support {self.operation}."
        raise HostError(
            "unsupported-operation",
            message if self.detail is None else f"{message} {self.detail}",
            status=501,
        )


def check_reads(
    reads: Mapping[str, ReadSpec],
    rules: Sequence[Rules],
    *,
    languages: Collection[str] = (),
    features: Collection[ReadFeature] = (),
) -> None:
    """Refuse reads and rules that need a language or read feature outside the given ones.

    `languages` names the transform and rules languages the reader runs, such
    as `("python",)`. `features` names the `ReadFeature`s it serves. Raises
    `HostError("unsupported-operation")` naming the first read or rules source
    that needs another, and what it needs.
    """
    served = " and ".join(languages) if languages else "no transforms or rules"
    for name, read in reads.items():
        if read.transform is not None and read.transform.language not in languages:
            raise HostError(
                "unsupported-operation",
                f"Read {name!r} has a {read.transform.language} transform, and the bound value "
                f"reader runs {served}.",
            )
        needed: dict[ReadFeature, bool] = {
            "pointer": bool(read.pointer),
            "size": read.size is not None,
        }
        for feature, needs in needed.items():
            if needs and feature not in features:
                raise HostError(
                    "unsupported-operation",
                    f"Read {name!r} needs the {feature!r} read feature, which the bound value "
                    "reader does not serve.",
                )
    for source in rules:
        if source.language not in languages:
            raise HostError(
                "unsupported-operation",
                f"The rules in {source.filename} are {source.language}, and the bound value "
                f"reader runs {served}.",
            )


_D = TypeVar("_D")


def require_driver(driver: _D | None, purpose: str) -> _D:
    """Return a usable driver, or raise when the slot is empty or closed.

    An empty slot raises `unsupported-operation`. A `ClosedDriver` raises its
    refusal.
    """
    if driver is None:
        raise HostError("unsupported-operation", f"No host adapter can {purpose}.")
    if isinstance(driver, ClosedDriver):
        driver.refuse()
    return driver


_REGISTRY: list[HostAdapter] = []
_REGISTRY_LOCK = threading.Lock()


def _checked(adapter: object) -> HostAdapter:
    if not isinstance(adapter, HostAdapter):
        raise TypeError("An adapter needs name, priority, and bind(context).")
    if not isinstance(adapter.name, str) or not adapter.name:
        raise ValueError("An adapter needs a nonempty name.")
    if type(adapter.priority) is not int:
        raise TypeError("An adapter priority must be an integer.")
    return adapter


def register_adapter(adapter: HostAdapter) -> None:
    """Register an adapter for every client in this process, replacing one with its name."""
    adapter = _checked(adapter)
    with _REGISTRY_LOCK:
        _REGISTRY[:] = [item for item in _REGISTRY if item.name != adapter.name]
        _REGISTRY.append(adapter)


def unregister_adapter(name: str) -> None:
    """Remove the registered adapter with this name, if there is one."""
    with _REGISTRY_LOCK:
        _REGISTRY[:] = [item for item in _REGISTRY if item.name != name]


def registered_adapters() -> tuple[HostAdapter, ...]:
    """Return the registered adapters in registration order."""
    with _REGISTRY_LOCK:
        return tuple(_REGISTRY)


def _entry_point_adapters() -> list[HostAdapter]:
    adapters = []
    for point in entry_points(group=ENTRY_POINT_GROUP):
        loaded = point.load()
        if isinstance(loaded, type) or not hasattr(loaded, "bind"):
            loaded = loaded()
        adapters.append(_checked(loaded))
    return adapters


def candidate_adapters(
    client: HostClient,
    adapters: Iterable[HostAdapter] = (),
    *,
    include_entry_points: bool = True,
) -> tuple[HostAdapter, ...]:
    """Order explicit, client, registered, installed, and built-in adapters by descending priority.

    Adapters with equal priority keep that order, with the built-in
    `MarimoAdapter` (priority 0) after other priority-0 adapters.
    """
    from ._marimo_adapter import MarimoAdapter

    candidates = [_checked(adapter) for adapter in adapters]
    candidates.extend(client.adapters)
    candidates.extend(registered_adapters())
    if include_entry_points:
        candidates.extend(_entry_point_adapters())
    candidates.append(MarimoAdapter())
    candidates.sort(key=lambda adapter: -adapter.priority)
    return tuple(candidates)


async def resolve_drivers(
    client: HostClient,
    notebook_id: str,
    *,
    snapshot: tuple[HostEvent, ...] = (),
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
    include_entry_points: bool = True,
) -> HostDrivers:
    """Bind the candidate adapters to a notebook and choose one driver per slot.

    A slot set in `drivers`, or in the client's `drivers`, wins over every
    adapter. Each other slot goes to the first candidate, in priority order,
    that binds a driver for it. `snapshot` defaults to the host catalog. The
    context's `marimo_version` comes from the notebook's runtime records.
    """
    if drivers is not None and not isinstance(drivers, HostDrivers):
        raise TypeError("drivers must be HostDrivers.")
    candidates = candidate_adapters(client, adapters, include_entry_points=include_entry_points)
    if not snapshot:
        snapshot = await client.snapshot(kinds=("host", "project", "notebook"))
    capabilities = await client.capabilities(notebook_id)
    runtimes = await client.snapshot(notebook_id, kinds=("runtime",))
    version = next(
        (
            row["marimo_version"]
            for event in runtimes
            if event.kind == "runtime"
            for row in [event.data.get("runtime")]
            if isinstance(row, dict) and isinstance(row.get("marimo_version"), str)
        ),
        None,
    )
    context = AdapterContext(client, notebook_id, capabilities, snapshot, marimo_version=version)
    sources = [override for override in (drivers, client.drivers) if override is not None]
    for adapter in candidates:
        if all(any(getattr(bound, slot) is not None for bound in sources) for slot in _SLOTS):
            break
        bound = adapter.bind(context)
        if not isinstance(bound, HostDrivers):
            raise TypeError(f"Adapter {adapter.name!r} must bind HostDrivers.")
        sources.append(bound)
    resolved = HostDrivers(
        inputs=next((d.inputs for d in sources if d.inputs is not None), None),
        overrides=next((d.overrides for d in sources if d.overrides is not None), None),
        values=next((d.values for d in sources if d.values is not None), None),
        resources=next((d.resources for d in sources if d.resources is not None), None),
    )
    context._drivers = resolved
    return resolved
