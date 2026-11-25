# Host communication

`HostClient` communicates with a loopback notebook host through the
[marimo host protocol](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md).
It can attach to a running host or start a separate host for a private
notebook copy. The [Python reference](../../docs/reference/python/host-client.md)
covers both connection paths.

## Discovery and authority

A discovery record identifies the process, its start time, the API URL, and
its bearer token. The client checks the record before trusting its
credentials. For an owned host, startup matches the process identity and
listener before connecting. An incompatible protocol or missing required
operation fails acquisition. The pinned workspace release exercises these
contracts in CI. Live clients negotiate the host protocol at runtime.

Permissions belong to the target notebook. A capability check distinguishes
operations the host offers, those the notebook permits, and those the client
can implement using permitted operations. A value read can use
`runtime.execute` when the host delegates scratch execution. Editor widget
operations require the separate site credential on a file-backed notebook.
When the host offers a native operation and the notebook denies it, the
client reports the denial.

## Connection lifetime

The catalog stream describes projects, notebooks, and runtimes. The
notebook stream contains documents, cell executions, variables, and
display items. Each stream begins with snapshot records and a `ready`
event. A client resuming from a cursor must handle `reset` by opening a new
snapshot. Treat IDs, cursors, etags, and code fingerprints as opaque.

Subscribe before submitting work when the caller needs the full event
sequence. Match the request key and accepted run ID to the resulting
events. Run-targeted cancellation lets another client's queued work
continue. Closing the client releases acquired HTTP responses and pending
requests, including those owned by an injected streaming transport.

Value reads name a variable binding and return its revision. Media handles
refer to bytes while the corresponding value is available. The recorder
copies each selected representation before changing states, then checks
the notebook's retained results again. Applications serving restricted
views own per-view grants for both the read and its media.

## Owning a notebook process

`open_host()` launches the notebook environment's `marimo` executable on
a notebook file or a project directory. A private copy shares project
environments and external data links. The client uses the host's catalog
to resolve authored paths to notebook IDs. Only notebook files in the
private copy qualify for ordinary input edits.

The host inherits the notebook environment's marimo cache settings.
`cache_cells=True` or `False` explicitly overrides the setting for an
owned host. The copy links `__marimo__/cache` to the source folder's
cache for reuse when native cell caching is enabled. With
`PYTHONPYCACHEPREFIX` set, the launcher rehomes the prefix in the temporary
directory and links the copy's mirrored cache to the author's mirrored cache.
`share_cache=False` gives each copy a fresh cache.

On marimo 0.26.0, a cached rerun of a notebook containing a matplotlib
figure can fail in later cells during matplotlib cleanup. Run that
notebook with `cache_cells=False` until its warm execution succeeds on the
chosen host release. The upstream host owns the stored computations and
their restoration behavior.

After startup, the caller explicitly starts the runtime and chooses cells
to run. Starting a host and obtaining permission to run a notebook are
separate lifecycle events. On exit the context closes its HTTP client,
stops its owned process tree, and releases its temporary directory. A
notebook may start subprocesses in another process group, so process
ownership cleanup extends beyond the HTTP shutdown request.

A borrowed notebook stays under the application's ownership. The state
driver uses current revisions when applying and restoring permitted
control values. marimo v1 cannot atomically combine that revision check
with delivering a widget write. An application that requires exclusive
input control should record on a dedicated host.
