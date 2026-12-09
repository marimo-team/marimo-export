# Host communication

`HostClient` communicates with a loopback notebook host through
[Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md).
It can attach to a running host or launch a separate host over a private
notebook copy through a `HostLauncher`. The
[Python reference](../../docs/reference/python/host-client.md) covers both
connection paths and the adapter SPI.

## Discovery, capabilities, and adapters

A discovery record identifies the process, its start time, the API URL, and
its bearer token. The client checks the record before trusting its
credentials. For an owned host, startup matches the process identity and
listener before connecting. An incompatible protocol or missing required
operation fails acquisition. The pinned workspace release exercises these
contracts in CI; live clients negotiate the host protocol at runtime.

Permissions belong to the target notebook. `HostClient.capabilities(notebook)`
returns `HostCapabilities(offered, permitted)`: the operations the host
advertises on its host record and the subset permitted on that notebook
record.

Capabilities beyond the core protocol are bound per notebook through four
driver slots in `HostDrivers` (`inputs`, `overrides`, `values`, `resources`).
`resolve_drivers()` evaluates explicit drivers, client drivers, and candidate
`HostAdapter`s (explicit, client-scoped, process-registered via
`register_adapter()`, and `marimo_export.adapters` entry points) in
descending `priority` order, with the built-in priority-0 `MarimoAdapter`
last.

An adapter closes a slot with a `ClosedDriver` instead of `None`: a
`DeniedDriver` when the host offers the operation and the notebook withholds
it, or an `UnsupportedDriver` when the host has no such capability. Claiming
the slot prevents any lower-priority adapter from falling back around the
refusal.

`MarimoAdapter` binds only on a marimo host: one whose notebook runtime
reports a `marimo_version` (`AdapterContext.marimo_version`), or whose
discovery record names it `marimo` (`HostClient.name`) before a runtime
starts. There it binds `PythonScratchValueReader` when `runtime.execute` is
permitted (or `DeniedDriver("runtime.execute")` when offered and withheld),
`PythonAstOverrideDriver` when `notebook.edit` is permitted,
`MarimoWidgetDriver` (over `MarimoWidgetChannel`) when `editor_access` is
present on a file-backed notebook, and `MarimoResourceReader`, which finds
and reads `public/` and `@file/` references.

## Connection lifetime

The catalog stream (`catalog_events()`) describes hosts, projects, and
notebooks. The notebook stream (`events(notebook_id)`) contains documents,
cell executions, variables, and display items. Each stream begins with
snapshot records and a `ready` event. A client resuming from a cursor must
handle `reset` by opening a new snapshot. Treat IDs, cursors, etags, and
code fingerprints as opaque.

Subscribe before submitting work when the caller needs the full event
sequence. Match the request key and accepted run ID to the resulting
events. Run-targeted cancellation lets another client's queued work
continue. A run submission is shielded from its caller's cancellation, so
the client always learns an accepted run's ID. Closing the client waits for
those submissions, cancels each run it submitted and has not seen complete,
closes connection-scoped objects stored via `client.shared()`, and releases
acquired HTTP responses and pending requests, including those owned by an
injected streaming transport.

Value reads name a variable binding and return its revision. Media handles
refer to bytes while the corresponding value is available. The recorder
copies each selected representation before changing states, then checks
the notebook's retained results again. Applications serving restricted
views own per-view grants for both the read and its media.

## Owning a notebook process

`open_host()` runs a `HostLauncher` (defaulting to `MarimoLauncher()`, or a
caller-supplied `SubprocessLauncher` or custom launcher) on a notebook file
or project directory. A private copy shares project environments and
external data links. The client uses the host's catalog to resolve authored
paths to notebook IDs. Only notebook files in the private copy
(`client.owns(notebook_id)`) qualify for ordinary input edits.

`MarimoLauncher()` inherits the notebook environment's marimo cache
settings; `MarimoLauncher(cache_cells=True)` or `False` explicitly overrides
the setting for an owned host. The private copy links `__marimo__/cache` to
the source folder's cache, creating the source directory when absent, so
native cell caching reuses computations across launches. With
`PYTHONPYCACHEPREFIX` set, the launcher rehomes the prefix in the temporary
directory and links the copy's mirrored cache to the author's mirrored cache.
When the source folder refuses the cache directory with a permission or
read-only filesystem error, that notebook keeps a private cache inside the
temporary directory. `share_cache=False` gives each copy a fresh cache.

On marimo 0.26.0, a cached rerun of a notebook containing a matplotlib
figure can fail in later cells during matplotlib cleanup. Run that
notebook with `MarimoLauncher(cache_cells=False)` (or CLI `--no-cache-cells`)
until its warm execution succeeds on the chosen host release. The upstream
host owns the stored computations and their restoration behavior.

After startup, the caller explicitly starts the runtime and chooses cells
to run. Starting a host and obtaining permission to run a notebook are
separate lifecycle events. On exit the context closes its HTTP client,
stops its owned process tree, and releases its temporary directory. A
notebook may start subprocesses in another process group, so process
ownership cleanup extends beyond the HTTP shutdown request.

## Borrowed hosts and compare-and-set

A borrowed notebook stays under its owner's lifetime. `StateDriver` passes
an expected `InputSnapshot` (controls, values, revisions, runtime ID) to
`InputDriver.set_values()` when applying and restoring permitted controls.

- When `InputDriver.atomic_cas` is `True`, the host verifies the expected
  revision and applies the write atomically, rejecting stale writes with
  `conflict` without overwriting another client's edit.
- When `InputDriver.atomic_cas` is `False` (as with `MarimoWidgetDriver`
  over marimo's editor kiosk), the driver checks before sending and cannot
  atomically combine that revision check with delivering the widget write.
  A widget write's response also omits the run that its reactive work joins,
  so the driver treats a control recreated before its next read of the
  variable records as recreated by its own run or write.
  [Restoring inputs](../../docs/reference/recorder.md#restoring-inputs)
  states the resulting interval. An application that requires exclusive
  input control without server-side CAS should record on an owned copy.
