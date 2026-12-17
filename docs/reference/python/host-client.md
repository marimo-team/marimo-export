---
title: "Host client and adapters"
description: "Connect to or launch a Host Protocol v1 server, bind adapters and drivers, run cells, and read values over HTTP."
---

# Host client and adapters

Contract for `marimo_export.host` and `marimo_export.host.experimental`:
launching or connecting to a
[Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md)
server over authenticated HTTP and
[server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html)
(SSE, one-way HTTP event streams), running cells, and binding capability drivers.
`marimo_export.host` follows Host Protocol v1. The adapter interface in
`marimo_export.host.experimental` can change in any minor release, and the
release notes list each change.

`MarimoAdapter` and `MarimoLauncher` support `marimo` hosts out of the box when
the [marimo executable](../compatibility#python-and-marimo) is on `PATH`.

```python
import asyncio
import json

from marimo_export.host import MediaHandle, open_host


async def main():
    async with open_host("report.py") as (host, (notebook,)):
        await host.start(notebook)
        await host.run_cells(notebook)
        snapshot = await host.snapshot(notebook, kinds=("variable",))
        summary = next(
            event.data["variable"]
            for event in snapshot
            if event.kind == "variable" and event.data["variable"]["name"] == "summary"
        )
        result = await host.read_value(
            notebook, summary["id"], pointer="/days", accept=("application/json",)
        )
        media = result.content
        data = (
            await host.read_media(notebook, media) if isinstance(media, MediaHandle) else media.data
        )
        print(json.loads(data))
        # 7


asyncio.run(main())
```

## Launch an owned host

```python
async with open_host(
    notebook: str | Path,
    *,
    key_factory: Callable[[], str] | None = None,
    copy: bool = True,
    required_operations: Collection[str] = ("runtime.start", "runtime.run"),
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
    **options: Unpack[LaunchOptions],
) as (host, notebook_ids): ...
```

Starts a Host Protocol v1 server for a notebook file or directory, waits for
discovery and startup catalog readiness, and yields `(host, notebook_ids)`.

- `notebook`: path to a notebook file (yields one ID) or project directory
  (yields startup catalog IDs, including subdirectories, or `()` for an indexed
  empty directory). Use `catalog_events()` for later catalog changes.
- `key_factory` (default: `None`): zero-argument callable generating request
  idempotency keys and `Marimo-Attachment-Identity` values.
- `copy` (default: `True`): serve a private copy of the project root (for a
  file, its parent directory). Exiting closes the client, terminates the
  launched process tree, and deletes the copy. Pass `copy=False` to serve the
  author folder in place. Ordinary inputs require an owned private copy
  (`host.owns(notebook_id)` is `True`).
- `required_operations` (default: `("runtime.start", "runtime.run")`):
  operations every opened notebook must permit before yielding.
- `adapters` (default: `()`), `drivers` (default: `None`): adapter and driver
  configuration attached to the yielded `HostClient`.
- `**options`: keys of [`LaunchOptions`](#launchers-and-launch-options).

`await host.notebook_files()` returns every notebook file in the catalog plus
the original file for owned copies. The [recorder](../recorder) rejects
destinations containing any of those files.

### Copy policy and preflight

```python
measure_copy(
    project: str | Path,
    *,
    exclude: Collection[str] = (),
    limit: int | None = None,
) -> int
```

Measures bytes requiring a full copy on the host's temporary filesystem. Links
and copy-on-write clones consume zero budget.

- Private copies link `__marimo__/cache` to the author's cache by default
  (`share_cache=True`), creating it if absent, or fall back to a private cache
  on read-only folders. Set `share_cache=False` (requires `copy=True`) for an
  isolated cache. An author `__marimo__` or `cache` symlink raises `ValueError`
  before launch.
- Python virtual environments (`pyvenv.cfg`) and conda environments
  (`conda-meta/`) are linked instead of copied. External symlinks keep their
  targets, so writes through them reach the original files.
- `exclude` patterns without a slash match names at any depth, while patterns
  with a slash match project-relative paths (such as `./draft.md` or
  `results/**/*.tmp`). Excluded directories are skipped with their contents.
- Exceeding `limit` (or `copy_limit` in `open_host()`) raises `CopyLimitError`
  with `.path`, `.size`, and `.limit`.

```python
from marimo_export.host import measure_copy, open_host

exclude = (".artifacts", "results/**/*.tmp")
budget = 128 * 1024**2
required_bytes = measure_copy("reports", exclude=exclude, limit=budget)

async with open_host("reports", exclude=exclude, copy_limit=budget) as (host, notebooks):
    for notebook in notebooks:
        await host.start(notebook)
```

### Launchers and launch options

`LaunchOptions` is a `TypedDict` accepted by `open_host()` and
[`record_notebook()`](../python-api#record-notebook):

| Key               | Type                        | Default                              | Behavior                                                                              |
| ----------------- | --------------------------- | ------------------------------------ | ------------------------------------------------------------------------------------- |
| `launcher`        | `HostLauncher`              | `MarimoLauncher()`                   | Starts the Host Protocol v1 server process                                            |
| `environment`     | `Mapping[str, str] \| None` | Process environment                  | Complete child environment (`PATH` resolves `argv[0]`, state dir selects `hosts-v1/`) |
| `share_cache`     | `bool`                      | `True`                               | Link the private copy's computation cache to the author's cache                       |
| `copy_limit`      | `int \| None`               | `None`                               | Nonnegative byte cap for full file copies (requires `copy=True`)                      |
| `exclude`         | `Collection[str]`           | `()`                                 | Project-relative glob patterns omitted from the copy (requires `copy=True`)           |
| `startup_timeout` | `float`                     | `60.0`                               | Seconds to publish discovery record and startup catalog                               |
| `timeout`         | `float`                     | `30.0` (`60.0` in `record_notebook`) | Seconds per request on the yielded client                                             |

A `HostLauncher` implements `name: str` and
`command(served: Path, *, port: int, secret: str) -> LaunchCommand`.
`open_host()` allocates a loopback port and random secret, runs
`LaunchCommand(argv, stdin=b"", environment={}, access_token=None)` in the
served folder, and attaches to that process's `hosts-v1/` record. Startup
failures include a bounded tail of child output with credentials redacted.

- `MarimoLauncher(command=("marimo",), *, arguments=(), cache_cells=None)`:
  launches headless `marimo edit` on loopback with
  the secret piped on stdin as the editor access token. `cache_cells=None`
  inherits marimo's config, while `True` or `False` overrides it. See
  [Cell caching](../../concepts/hosts-and-adapters#cell-caching) for
  `PYTHONPYCACHEPREFIX` linking and the marimo 0.26.0 matplotlib caveat.
- `SubprocessLauncher(argv, *, environment=None, pass_secret=False)`: launches
  any Host Protocol v1 server from a template supporting `{notebook}`,
  `{folder}`, and `{port}` (required). With `pass_secret=True`, writes the
  secret to stdin and sets `access_token`.

```python
from marimo_export.host import SubprocessLauncher, open_host

custom = SubprocessLauncher(
    ["my-host", "serve", "{notebook}", "--host", "127.0.0.1", "--port", "{port}"],
    pass_secret=True,
)
async with open_host("report.py", launcher=custom) as (host, (notebook,)):
    await host.start(notebook)
```

## Connect to an existing host

```python
discover_hosts(*, directory: Path | None = None, environment: Mapping[str, str] | None = None) -> tuple[HostRecord, ...]
hosts_directory(environment: Mapping[str, str] | None = None) -> Path

async def connect_host(
    url: str,
    token: str,
    *,
    access_token: str | None = None,
    timeout: float = 30.0,
    key_factory: Callable[[], str] | None = None,
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
    allow_insecure_http: bool = False,
) -> HostClient: ...

HostClient(
    api_url: str,
    token: str,
    *,
    access_token: str | None = None,
    timeout: float = 30.0,
    key_factory: Callable[[], str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
    name: str | None = None,
    allow_insecure_http: bool = False,
)

HostClient.from_record(
    record: HostRecord,
    *,
    access_token: str | None = None,
    timeout: float = 30.0,
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
) -> HostClient
```

- `discover_hosts()` reads validated `HostRecord` entries (process identity, API
  URL, bearer token, name) from `hosts_directory(environment)`. Pass
  `environment=` for another process's `XDG_STATE_HOME` / `HOME` (`USERPROFILE`
  on Windows), or `directory=` to read a `hosts-v1` folder directly.
- `connect_host()` verifies the server speaks Host Protocol v1 (raising
  `HostError("unsupported-protocol")` otherwise) and returns an open
  `HostClient`.
- `api_url` is the host API URL, such as
  `https://hub.example.com/api/host/v1` or a discovery record's
  `http://127.0.0.1:2718/api/marimo/v1`. It uses `https`, or `http` on a
  loopback address (`localhost`, `127.0.0.0/8`, or `::1`). Over `http` to any
  other address the bearer and editor tokens cross the network in cleartext,
  so the client raises `ValueError` unless `allow_insecure_http=True`. A URL
  with userinfo, a query, a fragment, dot segments, whitespace, or a backslash
  raises `ValueError`.
- The client never follows redirects. A `3xx` answer raises `HostError` with
  that status, and the credentials go to the configured URL alone. TLS
  certificates are verified. A remote host honors `HTTPS_PROXY`,
  `HTTP_PROXY`, `ALL_PROXY`, `NO_PROXY`, `SSL_CERT_FILE`, and `SSL_CERT_DIR`.
  A loopback host ignores them.
- `timeout` bounds the wait for a response's headers, retries included, and
  raises `HostError("timeout")` when it passes. An accepted event stream stays
  open past it. A GET, or a request with an `Idempotency-Key` in `key` or
  `headers`, that the host answers with `503` goes out again with the same key
  after the host's `Retry-After`, at least 0.25 seconds (or a backoff of 1, 2,
  4, then 8 seconds), while the retry can start within `timeout`. Then it
  raises `HostError("unavailable")`. A host that starts runtimes on demand
  needs a `timeout` above its start time.
- `access_token` needs an API URL that ends in `/api/marimo/v1`, because
  marimo's editor and notebook files live at that URL's origin.
- A `409` problem of type `urn:marimo:problem:decision-required` raises
  `HostError("decision-required")` with the host's choices in `error.problem`.
  Pass the chosen options to `start(decisions=...)` or `save(decisions=...)`,
  which sends a new key.
- Enter `HostClient` with `async with` or call `await host.aclose()`. Closing
  cancels unfinished client runs (`run`, `execute`, `run_cells`), closes
  connection-scoped objects from `host.shared()`, and closes HTTP connections
  while leaving borrowed hosts running.

| Client member                           | Contract                                                                                          |
| --------------------------------------- | ------------------------------------------------------------------------------------------------- |
| `host.name`                             | Discovery record host label (such as `"marimo"`), or `None` unless passed to `HostClient`         |
| `host.editor_access`                    | `True` when `access_token` is set, otherwise `False`                                              |
| `host.editor_url`                       | Editor URL containing `access_token`, or `None` without editor access (keep out of logs and URLs) |
| `host.owns(notebook_id)`                | `True` when this client owns an active private copy of `notebook_id`                              |
| `await host.resolve(path)`              | Notebook ID matching `path` in the catalog, or `None` (always `None` for `path: null` notebooks)  |
| `await host.notebook_path(notebook_id)` | Catalog `Path` served for `notebook_id`, or raises `HostError("not-found")`                       |
| `await host.notebook_files()`           | All catalog notebook paths (plus original author paths for owned copies)                          |
| `host.shared(key, factory)`             | Returns or creates a connection-scoped object closed on `aclose()` via `aclose()` or `close()`    |

## Core protocol operations and events

| Operation                                                              | Contract                                                                                                                 |
| ---------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ |
| `await host.capabilities(notebook_id)`                                 | Returns `HostCapabilities(offered, permitted)` for `notebook_id`                                                         |
| `await host.operations(notebook_id=None)`                              | Returns `frozenset[str]` of operations advertised on the host or one notebook                                            |
| `await host.require(notebook_id, operations)`                          | Checks every operation is offered and permitted. Raises `forbidden` if withheld, or `unsupported-operation` if unoffered |
| `await host.start(notebook_id, *, key=None, decisions=None)`           | Starts the runtime and waits for its `ready` record                                                                      |
| `await host.stop(notebook_id, *, key=None)`                            | Requests runtime shutdown                                                                                                |
| `await host.restart(notebook_id, *, key=None)`                         | Restarts the runtime and returns the runtime record                                                                      |
| `await host.interrupt(notebook_id, *, key=None)`                       | Interrupts running cells and returns the runtime record                                                                  |
| `await host.run_cells(notebook_id, *, submitted=None)`                 | Runs all document cells with observed etags and awaits completion                                                        |
| `await host.run(notebook_id, cells, *, key=None)`                      | Submits selected cells by ID (with optional etags) and returns the accepted run (shielded until accepted)                |
| `await host.execute(notebook_id, code, *, key=None)`                   | Runs scratch Python against current notebook values and returns the accepted run                                         |
| `await host.follow_run(notebook_id, run_id)`                           | Awaits the terminal run record and its outcome                                                                           |
| `await host.cancel(notebook_id, run_id, *, key=None)`                  | Requests cancellation of `run_id`                                                                                        |
| `await host.edit(notebook_id, changes, *, key=None)`                   | Submits a Host Protocol document edit                                                                                    |
| `await host.save(notebook_id, *, etag=None, decisions=None, key=None)` | Saves the notebook, optionally fenced with `If-Match` `etag`                                                             |
| `await host.reply_input(notebook_id, input_id, value, *, key=None)`    | Answers a pending `input()` request with a string                                                                        |
| `await host.emit(notebook_id, event_type, data, *, key=None)`          | Emits a namespaced custom event when `notebook.emit` is permitted                                                        |

Snapshots and live SSE streams:

- `await host.snapshot(notebook_id=None, *, kinds=(), max_bytes=128 << 20) -> tuple[HostEvent, ...]`:
  returns initial records through `ready`.
- `async with host.events(notebook_id, *, kinds=(), cursor=None, run_id=None, headers=None, max_event_bytes=40 << 20) as stream`:
  streams a notebook snapshot through `ready` and live changes, sending
  `Marimo-Attachment-Identity`.
- `async with host.catalog_events(*, kinds=(), cursor=None, headers=None, max_event_bytes=40 << 20) as stream`:
  streams host, project, and notebook catalog events.

Each `HostEvent` exposes `.kind`, `.data`, and resume cursor `.id`
(`str | None`). Pass the last cursor to `cursor=` to resume, and rebuild from a
fresh snapshot if the stream emits `reset`.

### Forward a host request

Custom adapters and gateways can call same-origin routes over the authenticated
client:

- `async with host.forward(method, path, *, params=None, body=None, editor=False, headers=None) as response`:
  streams the upstream
  [HTTPX response](https://www.python-httpx.org/async/#streaming-responses),
  including error statuses.
- `async with host.response(method, path, *, params=None, body=None, key=None, editor=False, headers=None) as response`:
  adds `Idempotency-Key` and JSON encoding, raising `HostError` on non-2xx
  replies (decoding `application/problem+json` into `error.problem`).
- `await host.request(method, path, *, params=None, body=None, key=None, editor=False, headers=None, max_bytes=40 << 20) -> dict[str, Any]`:
  reads one bounded JSON object.

Pass `editor=True` to target routes under the host origin using `access_token`
instead of the Host Protocol v1 API URL and bearer token.

## Capability adapters and drivers

Import the names in this section from `marimo_export.host.experimental`.

`HostDrivers` defines four driver slots beyond the core protocol:

| Slot        | Driver protocol        | Methods and purpose                                                                                                                                  |
| ----------- | ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| `inputs`    | `InputDriver`          | `atomic_cas`, `read_state(notebook_id, *, names=None, snapshot=None)`, `set_values(notebook_id, values, *, expected=None, key=None, submitted=None)` |
| `overrides` | `SourceOverrideDriver` | `snapshot_kinds`, `plan(snapshot, names)`, `rewrite(cell_code, cell_id, plan, values)`                                                               |
| `values`    | `ValueReader`          | `check(reads, rules)`, `read(...)`, `read_media(notebook_id, handle, *, max_bytes=...)`                                                              |
| `resources` | `ResourceReader`       | `references(data, mimetype, *, parent=None)`, `read_file(notebook_id, path, *, max_bytes=..., read_timeout=None)`                                    |

`HostClient.read_value()`, `read_media()`, and `read_file()` delegate to the
resolved `values` and `resources` drivers. `record()` and `discover_states()`
resolve all four slots once per notebook through `resolve_drivers()`.

### Validating reads with `check()` and `check_reads()`

```python
check_reads(
    reads: Mapping[str, ReadSpec],
    rules: Sequence[Rules],
    *,
    languages: Collection[str] = (),
    features: Collection[ReadFeature] = (),
) -> None
```

`ValueReader.check(reads, rules)` runs before any input changes (`record()`
checks all named reads and session rules, `read()` checks its single read). Use
`check_reads()` to declare supported `languages` and `ReadFeature` values
(`"pointer"` and `"size"`). Unsupported reads or rules raise
`HostError("unsupported-operation")` naming the first failure.

`ValueReader.read(...)` returns `ValueRead(variable_id, revision, content, accepted)`.
When `revision` is given, the read binds to that variable revision. A reader
that finds another one raises `HostError("conflict")` instead of returning the
newer value. A concrete `accepted` must match `content.mimetype`, or
`ValueRead` raises `HostError("invalid-response")`.

### Resolution order and closed drivers

```python
await resolve_drivers(
    client: HostClient,
    notebook_id: str,
    *,
    snapshot: tuple[HostEvent, ...] = (),
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
    include_entry_points: bool = True,
) -> HostDrivers
```

A `HostAdapter` implements `name: str`, `priority: int`, and
`bind(context: AdapterContext) -> HostDrivers`. `AdapterContext` provides
`client`, `notebook_id`, `capabilities`, `snapshot`, `marimo_version`,
`notebook()`, and `drivers()` (callable after binding).

Each slot resolves independently:

1. Non-`None` slots in explicit `drivers`, then `client.drivers`.
2. Adapters from explicit `adapters`, `client.adapters`, `register_adapter()`,
   and the `marimo_export.experimental.adapters` entry-point group, sorted by descending
   `priority` (keeping order on ties).
3. Built-in `MarimoAdapter` (priority `0`) last.
4. First non-`None` driver for the slot wins.

A closed slot blocks lower-priority fallback:

| Closed driver                  | Bind when                                                                                              | Raises on use                                    |
| ------------------------------ | ------------------------------------------------------------------------------------------------------ | ------------------------------------------------ |
| `DeniedDriver(operation)`      | Host offers `operation` in `capabilities.offered`, notebook withholds it from `capabilities.permitted` | `HostError("forbidden", status=403)`             |
| `UnsupportedDriver(operation)` | Host cannot serve the capability (for example, serves no notebook files)                               | `HostError("unsupported-operation", status=501)` |

A closed driver's `check()` refuses every read, and its `references()` yields
nothing. `require_driver(driver, purpose)` raises a closed driver's refusal or
`HostError("unsupported-operation")` for `None`.

### Built-in `MarimoAdapter`

`MarimoAdapter` (priority `0`) binds only on a marimo host. A discovery record
named `marimo` identifies one before the runtime starts. A host configured by
URL (`client.name is None`) is a marimo host while its runtime reports
`context.marimo_version`. An explicitly named other host never binds, because
its runtime version can describe an unrelated engine:

| Slot        | Built-in driver            | Binding condition                                                                                                                                                                            |
| ----------- | -------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `inputs`    | `MarimoWidgetDriver`       | `client.editor_access` is `True` and notebook is file-backed (`atomic_cas` is `False`, uses `MarimoWidgetChannel`). Otherwise an `UnsupportedDriver` names the missing editor access or file |
| `overrides` | `PythonAstOverrideDriver`  | `"notebook.edit"` permitted (`DeniedDriver("notebook.edit")` if offered and withheld)                                                                                                        |
| `values`    | `PythonScratchValueReader` | `"runtime.execute"` permitted (`DeniedDriver("runtime.execute")` if offered and withheld)                                                                                                    |
| `resources` | `MarimoResourceReader`     | Always bound for `public/` and `@file/<length>-<name>` paths. Reads raise `unsupported-operation` when the API URL does not end in `/api/marimo/v1`                                          |

`PythonScratchValueReader` runs the
[runtime value read program](../read-program) via `runtime.execute`, checks
syntax in `check()` (`invalid-request`, status 400 with file and line), runs
reads with transforms or supplied rules twice in one execution to catch
nondeterminism (`nondeterministic`, status 409), tries later `accept` types when
a representation exceeds `max_bytes` (`too-large`, status 413 if none fit), and
raises `read-failed` (status 500) immediately when a transform or supplied rule
raises.

### Registering a custom adapter

```python
from collections.abc import Iterable, Mapping, Sequence

from marimo_export.host import HostClient, MediaHandle, Revision, ValueMedia, ValueRead
from marimo_export.host.experimental import (
    AdapterContext,
    DeniedDriver,
    HostDrivers,
    UnsupportedDriver,
    check_reads,
)
from marimo_export.values import ReadSpec, Rules, Size, Transform

CUSTOM_VALUE_OP = "com.example.variable.read"


class ExampleValueReader:
    def __init__(self, client: HostClient) -> None:
        self.client = client

    def check(self, reads: Mapping[str, ReadSpec], rules: Sequence[Rules]) -> None:
        check_reads(reads, rules, features=("pointer",))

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
        max_bytes: int = 64 * 1024 * 1024,
    ) -> ValueRead:
        row = await self.client.request(
            "GET",
            f"notebooks/{notebook_id}/example/variables/{variable_id}",
            params={"pointer": pointer, "accept": ",".join(accept)},
            max_bytes=max_bytes * 2 + 65536,
        )
        rev = Revision(row["revision"]["execution_id"], row["revision"]["update"])
        media = ValueMedia(row["mimetype"], row["data"])
        return ValueRead(variable_id, rev, media, row["accepted"])

    async def read_media(
        self, notebook_id: str, handle: MediaHandle, *, max_bytes: int = 64 * 1024 * 1024
    ) -> bytes:
        async with self.client.response(
            "GET", f"notebooks/{notebook_id}/example/media/{handle.media_id}"
        ) as reply:
            return await reply.aread()


class ExampleHostAdapter:
    name = "com.example.host"
    priority = 100

    def bind(self, context: AdapterContext) -> HostDrivers:
        caps = context.capabilities
        if CUSTOM_VALUE_OP in caps.permitted:
            values = ExampleValueReader(context.client)
        elif CUSTOM_VALUE_OP in caps.offered:
            values = DeniedDriver(CUSTOM_VALUE_OP)
        else:
            values = None
        return HostDrivers(values=values, resources=UnsupportedDriver("notebook files"))
```

Register an adapter per call/client (`adapters=(ExampleHostAdapter(),)`),
process-wide (`register_adapter()`, `registered_adapters()`,
`unregister_adapter(name)`), or via Python entry points:

```toml
[project.entry-points."marimo_export.experimental.adapters"]
example_host = "example_host.adapter:ExampleHostAdapter"
```

Custom `InputDriver` classes with server-side compare-and-set set
`atomic_cas = True`, check `expected` (`InputSnapshot`), raise
`HostError("conflict")` on stale revisions without modifying controls, and call
`submitted()` at most once when a write may have reached the runtime. Use
`validate_widget_request()` for `set_values`, `invoke`, or `model` requests, and
store connection-scoped state via `client.shared(key, factory)`.

## Values, media, and files

```python
await host.read_value(
    notebook_id: str,
    variable_id: str,
    *,
    variable_name: str | None = None,
    revision: Revision | None = None,
    pointer: str = "",
    transform: Transform | None = None,
    accept: Sequence[str] = (),
    size: Size | None = None,
    rules: Sequence[Rules] = (),
    max_bytes: int = 64 << 20,
) -> ValueRead

await host.read_media(
    notebook_id: str,
    handle: MediaHandle,
    *,
    max_bytes: int = 64 << 20,
) -> bytes

await host.read_file(
    notebook_id: str,
    path: str,
    *,
    max_bytes: int = 64 << 20,
    read_timeout: float | None = None,
) -> tuple[str, bytes]
```

- `read_value()` calls the resolved `ValueReader` and returns
  `ValueRead(variable_id, revision, content, accepted)`. `pointer` is a
  [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901). To read by variable
  name and get verified bytes directly, use
  [`marimo_export.read()`](../python-api#read-a-live-value).
- `content` is inline `ValueMedia(mimetype, data, width=None, height=None)`
  (call `.decoded()` for raw bytes) or a
  `MediaHandle(media_id, mimetype, size, width=None, height=None)`. Fetch a
  handle with `read_media()` while its variable revision stays current.
- `read_file()` calls the resolved `ResourceReader` and returns
  `(content_type, bytes)` for `public/<path>` or marimo virtual files
  `@file/<length>-<name>`. `file_length(path)` returns the declared byte length
  for `@file/...`, `None` for `public/...`, and raises `ValueError` otherwise.

## Errors

Protocol, driver, and transport failures raise `HostError` with `.code`,
optional HTTP `.status`, and optional `.problem`
([RFC 9457 Problem Details](https://www.rfc-editor.org/rfc/rfc9457), preserving
extension fields such as `path`, `value_type`, `available`, and `fix`). A host
`type: "urn:marimo:problem:<slug>"` sets `code` to `<slug>`. Other HTTP errors
map to `invalid-request` (400), `unauthorized` (401), `forbidden` (403),
`not-found` (404), `not-acceptable` (406), `conflict` (409), `too-large` (413),
`unsupported-operation` (501), `unavailable` (503), or `host-error`.

| `HostError.code`        | Raised when                                                                                                                                                       |
| ----------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `unsupported-protocol`  | Host serves no v1 catalog, or an owned host publishes another protocol version                                                                                    |
| `no-host-record`        | Owned host exits or hits `startup_timeout` before publishing its discovery record                                                                                 |
| `unauthorized`          | Host or editor rejects the credential                                                                                                                             |
| `forbidden`             | Notebook withholds an offered operation (including via `DeniedDriver`), or ordinary overrides target a borrowed notebook                                          |
| `unsupported-operation` | No adapter claims a required slot, an `UnsupportedDriver` closes it, `ValueReader.check()` refuses a read, or host lacks the operation                            |
| `not-found`             | Notebook, variable, media handle, file, or record is absent                                                                                                       |
| `not-acceptable`        | Value has no representation in the accepted media types (HTTP 406)                                                                                                |
| `conflict`              | Notebook, cell, variable, or control changed between observations, atomic CAS failed, overlapping `record()` runs on one notebook, or an idempotency key collides |
| `stale`                 | Host evicted or expired the run or runtime being followed                                                                                                         |
| `reset`                 | Host resets a snapshot or run stream                                                                                                                              |
| `no-runtime`            | Operation requires an active notebook runtime                                                                                                                     |
| `runtime-changed`       | Runtime that accepted earlier work was replaced                                                                                                                   |
| `run-failed`            | Cell run fails or is cancelled                                                                                                                                    |
| `timeout`               | Request exceeds `timeout`, or owned host catalog startup exceeds `startup_timeout`                                                                                |
| `unavailable`           | Host answers `503` and the next retry would start after `timeout`                                                                                                 |
| `decision-required`     | Host needs a choice, such as an editor takeover, before it starts a runtime or saves (HTTP 409)                                                                   |
| `connection-failed`     | Transport fails, or stream closes before the awaited record                                                                                                       |
| `closed`                | Client or widget channel is closed                                                                                                                                |
| `too-large`             | Response, event, snapshot, value, media handle, or file exceeds its byte limit                                                                                    |
| `invalid-response`      | Host returns data outside the protocol or an unaccepted media type                                                                                                |
| `invalid-request`       | Invalid widget request fields, bad request key (> 256 chars, empty, non-ASCII, or unprintable), or unloadable transform or `Rules` file                           |
| `nondeterministic`      | Read with a transform or supplied rules gave different bytes on a second run or across slices (HTTP 409)                                                          |
| `read-failed`           | Transform, supplied rule, or pointer step raised an exception, or host could not execute the read (HTTP 500)                                                      |
| `invalid-control`       | Named variable holds no recordable control, rejects the value, or has an invalid domain                                                                           |
| `value-rejected`        | Control does not settle at the written value                                                                                                                      |
| `busy`                  | `MarimoWidgetChannel` holds 4,096 active kiosk write receipts (5-minute retention)                                                                                |
| `uncertain`             | Retry reuses a `MarimoWidgetChannel` key whose outcome is unknown                                                                                                 |
| `host-error`            | Host returns any other failed HTTP status                                                                                                                         |

The [recorder](../recorder) adds five `HostError` codes:

| `HostError.code`  | Raised when                                                                                                                                                  |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `invalid-input`   | Ordinary input lacks a single live binding from a succeeded cell with visible source, holds non-portable JSON, or is assigned in the cell's final expression |
| `too-many-states` | Discovered control domain or matrix exceeds `max_states`                                                                                                     |
| `invalid-file`    | Output references a malformed file path or a file outside `public/`                                                                                          |
| `sensitive-input` | Recorded output contains a password control                                                                                                                  |
| `unreachable`     | Host closes the recording snapshot stream before `ready`                                                                                                     |
