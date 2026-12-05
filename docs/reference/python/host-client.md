---
title: Python host client
description: Connect to or launch a Host Protocol v1 server, bind capability adapters and drivers, run cells, and read values over HTTP.
---

# Python host client

`marimo_export.host` is a host-agnostic client for
[Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md)
servers. `HostClient` speaks the core protocol over authenticated loopback
HTTP and server-sent events. Capability adapters (`HostAdapter`) bind four
narrow driver slots (`inputs`, `overrides`, `values`, `resources`) beyond
the core protocol, and launchers (`HostLauncher`) start any Host Protocol v1
server process for `open_host()`.

The built-in `MarimoAdapter` and `MarimoLauncher` in `marimo_export.host.marimo`
support plain `marimo` hosts out of the box. Install `marimo-export` in the
client environment and put the
[marimo executable](../compatibility#python-and-marimo) on `PATH` to use
them. External hosts and applications plug in by implementing a `HostAdapter`
and, when needed, a `HostLauncher` or `SubprocessLauncher`.

This example opens the
[quickstart notebook](../../guide/getting-started#create-the-notebook),
runs its cells, and reads the `days` field of the Python variable `summary`.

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


asyncio.run(main())
```

The quickstart's slider starts at 7, so the program prints `7`.

## Launch an owned host

### Files and directories

`open_host(path)` yields `(host, notebook_ids)`. A file yields one ID. A
directory yields the IDs in the host's startup catalog, including notebooks
in subdirectories. An indexed empty directory yields an empty tuple. If the
host marks the project index as partial, the tuple contains the notebooks it
discovered. Use `catalog_events()` to observe subsequent changes.

```python
from pathlib import Path
from marimo_export.host import open_host

async with open_host("reports") as (host, notebook_ids):
    selected = await host.resolve(Path("reports/monthly/revenue.py"))
    if selected in notebook_ids:
        await host.start(selected)
```

By default, `open_host()` serves a private copy of the project. For a file,
the project root is its parent directory. The context closes the client,
stops the entire process tree it launched, and removes the copy on exit.
Use `copy=False` to open the author's project in place. Recording ordinary
input overrides requires a notebook in a private copy owned by the client
(`host.owns(notebook_id)`).

`await host.notebook_files()` returns the file of each notebook in the
host's catalog. For a notebook opened in a private copy, it also returns the
author's file. The [recorder](../recorder) rejects a destination directory
that contains any of these files.

### Copy policy and preflight

A private copy links each notebook's `__marimo__/cache` to the same
directory in the author's folder and creates that directory when it is
absent. When the author's folder refuses the directory, as a read-only
checkout does, the notebook gets a private cache for this launch. Set
`share_cache=False` to give every notebook in the copy a private cache.
The context removes private caches with the copy on exit. An author's
`__marimo__` or `cache` entry that is a link raises `ValueError` before
launch. `share_cache=False` requires `copy=True`.

The copy links Python virtual environments (identified by `pyvenv.cfg`) and
conda environments (identified by `conda-meta/`). A launcher such as
`MarimoLauncher(command=("uv", "run", "marimo"))` can use the project's
existing environment. Links to external data retain their targets. Writes
through those links reach the original files.

```python
from marimo_export.host import measure_copy, open_host

exclude = (".artifacts", "results/**/*.tmp")
budget = 128 * 1024**2
required_bytes = measure_copy("reports", exclude=exclude, limit=budget)

async with open_host("reports", exclude=exclude, copy_limit=budget) as (host, notebooks):
    for notebook in notebooks:
        await host.start(notebook)
```

`measure_copy(project, *, exclude=(), limit=None)` measures the bytes that
require a full copy on the host's temporary filesystem. Links and
copy-on-write clones consume zero budget. A pattern with no slash matches
names at any depth. A pattern with a slash matches a path relative to the
project root. For example, `./draft.md` excludes the root draft and `**`
matches zero or more directory components. Excluded directories are skipped
with their contents.

Preflight raises `CopyLimitError` as soon as the running total exceeds
`limit`. Its `path` is the project root, `size` is the bytes required
through the file that crossed the budget, and `limit` is the budget.
`open_host()` enforces `copy_limit` while copying, including changes since
preflight. Notebook code retains the host process's filesystem and network
access.

### Launchers and launch options

The `LaunchOptions` typed dictionary declares the keyword arguments that
configure the launched process and its private copy: `launcher`,
`environment`, `share_cache`, `copy_limit`, `exclude`, `startup_timeout`,
and `timeout`. `open_host()` and
[`record_notebook()`](../python-api#record-notebook) accept the same keys,
plus `adapters=()` and `drivers=None` to configure driver binding on the
yielded client.

```python
from marimo_export.host import LaunchOptions, open_host
from marimo_export.host.marimo import MarimoLauncher

launch = LaunchOptions(
    launcher=MarimoLauncher(command=("uv", "run", "marimo"), arguments=("--sandbox",)),
    share_cache=False,
    startup_timeout=120.0,
)
async with open_host("report.py", **launch) as (host, (notebook,)):
    await host.start(notebook)
```

`launcher` implements the `HostLauncher` protocol (`name: str` and
`command(served: Path, *, port: int, secret: str) -> LaunchCommand`).
`open_host()` chooses a loopback port and a fresh random access secret, runs
the returned `LaunchCommand(argv, stdin=b"", environment={}, access_token=None)`
in the served folder, and connects to the discovery record that the process
publishes in `hosts-v1/`.

- `MarimoLauncher(command=("marimo",), *, arguments=(), cache_cells=None)`
  (in `marimo_export.host.marimo`) is the default launcher. It starts
  `marimo edit` headless on loopback with the secret passed on standard input
  as the editor access token. `command` is the executable prefix, `arguments`
  adds flags such as `("--sandbox",)`, and `cache_cells` overrides marimo's
  automatic cell-cache setting (`None` keeps marimo's configuration).
- `SubprocessLauncher(argv, *, environment=None, pass_secret=False)` runs
  any Host Protocol v1 server from an argument template. Each `{notebook}`
  becomes the served file or directory, each `{folder}` the directory that
  holds a served file (or the served directory itself), and each `{port}`
  the chosen loopback port. With `pass_secret=True`, the launcher writes the
  secret to standard input and passes it to `HostClient` as `access_token`.

```python
from marimo_export.host import SubprocessLauncher, open_host

custom = SubprocessLauncher(
    ["my-host", "serve", "{notebook}", "--host", "127.0.0.1", "--port", "{port}"],
    pass_secret=True,
)
async with open_host("report.py", launcher=custom) as (host, (notebook,)):
    await host.start(notebook)
```

`environment` supplies the complete child environment. Its `PATH` resolves
`argv[0]`, and its state directory selects where the host publishes its
discovery record. Pass `key_factory` to `open_host()` to choose default
request keys and attachment identities. `startup_timeout` defaults to 60
seconds for discovery and catalog readiness; `timeout` defaults to 30
seconds for requests on the yielded client (`record_notebook()` defaults
`timeout` to 60 seconds). Startup failures include a bounded tail of the
child's output with credentials redacted.

### Cell caching

`MarimoLauncher()` leaves automatic cell caching to the notebook and marimo
configuration (off by default on marimo 0.26.0). To opt in for one owned
host, pass `launcher=MarimoLauncher(cache_cells=True)`. To opt in per
notebook, add the following to its
[inline script metadata](https://peps.python.org/pep-0723/):

```python
# /// script
# [tool.marimo.runtime]
# cache_cells = true
# ///
```

Later hosts reuse computations through the linked cache directory. When
`PYTHONPYCACHEPREFIX` is set, `open_host()` rehomes that prefix in the
temporary directory and links the copy's mirrored cache to the author's
mirrored cache. On marimo 0.26.0, restoring a cached matplotlib figure can
leave later cells unable to clean up figures; pass
`launcher=MarimoLauncher(cache_cells=False)` for affected notebooks.

## Connect to an existing host

`discover_hosts()` returns local `HostRecord` objects with a validated
process identity, API URL, and bearer token. It reads the `hosts-v1` state
directory for this process. Pass `environment=` to resolve the directory
from another process's `XDG_STATE_HOME` and `HOME` (or `USERPROFILE` on
Windows), or `directory=` to read a `hosts-v1` directory directly.
`hosts_directory(environment=None)` returns the path `discover_hosts()`
reads.

Use `connect_host(url, token, *, access_token=None, timeout=30.0, key_factory=None, adapters=(), drivers=None)`
to connect and immediately verify that the server speaks Host Protocol v1
(raising `unsupported-protocol` otherwise), or build a client directly with
`HostClient.from_record(record, ...)` or
`HostClient(api_url, token, *, access_token=None, timeout=30.0, key_factory=None, adapters=(), drivers=None, name=None)`.
Enter the client with `async with` (or call `await client.aclose()`).
`host.name` is the label of the host's discovery record, such as `marimo`.
`from_record()` and `open_host()` set it, and a client configured by URL
has `None` unless the caller passes `name`.

`await host.resolve(path)` returns the notebook ID for a path in the host's
catalog, or `None`. Closing a client cancels the runs it submitted with
`run`, `execute`, or `run_cells` that have not completed, closes any
connection-scoped objects stored via `host.shared(key, factory)`, and
releases its HTTP connections. The host and runtime remain owned by the
process that started them.

Keep bearer and editor tokens out of logs and URLs. `host.editor_url` is the
link that opens the host's marimo editor when `access_token` is set, or
`None` otherwise; share it only with the person editing the notebook.

## Core protocol operations and events

| Operation                                                           | Result                                                                                                                                  |
| ------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| `await host.capabilities(notebook)`                                 | Returns `HostCapabilities(offered, permitted)` with the operations the host offers and the subset this notebook grants.                 |
| `await host.operations(notebook=None)`                              | Returns the `frozenset[str]` of operations advertised on the host record or on one notebook record.                                     |
| `await host.require(notebook, operations)`                          | Checks that every operation is offered and permitted; raises `forbidden` if offered and withheld, or `unsupported-operation` if absent. |
| `await host.start(notebook, *, key=None, decisions=None)`           | Starts the runtime and waits for its `ready` record.                                                                                    |
| `await host.stop(notebook, *, key=None)`                            | Requests runtime shutdown.                                                                                                              |
| `await host.restart(notebook, *, key=None)`                         | Restarts the notebook's runtime and returns the host's runtime record.                                                                  |
| `await host.interrupt(notebook, *, key=None)`                       | Interrupts running cells and returns the host's runtime record.                                                                         |
| `await host.run_cells(notebook, *, submitted=None)`                 | Runs the document's cells with their observed etags and waits for a successful run.                                                     |
| `await host.run(notebook, cells, *, key=None)`                      | Submits selected cells by ID (with optional etags) and returns the accepted run. Shielded against caller cancellation until accepted.   |
| `await host.execute(notebook, code, *, key=None)`                   | Submits scratch Python against current notebook values and returns the accepted run.                                                    |
| `await host.follow_run(notebook, run_id)`                           | Waits for the completed run record, including its outcome.                                                                              |
| `await host.cancel(notebook, run_id, *, key=None)`                  | Requests cancellation of the identified run.                                                                                            |
| `await host.edit(notebook, changes, *, key=None)`                   | Submits a host-protocol document edit.                                                                                                  |
| `await host.save(notebook, *, etag=None, decisions=None, key=None)` | Persists the notebook to the host's store, optionally fenced by `If-Match` `etag`.                                                      |
| `await host.reply_input(notebook, input_id, value, *, key=None)`    | Answers a pending `input()` request with a string value.                                                                                |
| `await host.emit(notebook, event_type, data, *, key=None)`          | Publishes a namespaced custom event when the notebook grants `notebook.emit`.                                                           |

`await host.snapshot(notebook=None, *, kinds=(), max_bytes=128 << 20)`
returns the initial records through `ready`. For continuing streams:

- `async with host.events(notebook_id, *, kinds=(), cursor=None, run_id=None, headers=None, max_event_bytes=40 << 20) as stream`
  streams one notebook's snapshot through `ready` and then live changes.
- `async with host.catalog_events(*, kinds=(), cursor=None, headers=None, max_event_bytes=40 << 20) as stream`
  streams the host catalog (`host`, `project`, and `notebook` records) and
  subsequent changes.

`HostEvent.kind` identifies the event, `.data` carries its JSON payload, and
`.id` is the resume cursor or `None`. Pass the last cursor as `cursor=` to
resume; handle `reset` by rebuilding from a fresh snapshot. Each notebook
stream sends a `Marimo-Attachment-Identity` header (generated from
`key_factory` unless supplied in `headers`).

### Forward a host request

A gateway or custom adapter can talk to same-origin routes through the
client's authenticated connection:

- `async with host.forward(method, path, *, params=None, body=None, editor=False, headers=None) as response`
  streams the upstream [HTTPX response](https://www.python-httpx.org/async/#streaming-responses),
  including error statuses.
- `async with host.response(method, path, *, params=None, body=None, key=None, editor=False, headers=None) as response`
  adds `Idempotency-Key` and JSON encoding, and raises `HostError` for
  non-2xx responses (decoding `application/problem+json` into `error.problem`).
- `await host.request(method, path, ..., max_bytes=40 << 20)` reads and
  decodes one bounded JSON object.

Pass `editor=True` to target routes under the host origin using
`access_token` instead of the Host Protocol v1 API URL and bearer token.

## Capability adapters and drivers

Host Protocol v1 covers lifecycle, runs, edits, and event streams. Four
narrow driver slots in `HostDrivers` supply the additional capabilities a
recorder or client needs:

| Slot        | Driver protocol        | Purpose                                                                                                                |
| ----------- | ---------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| `inputs`    | `InputDriver`          | Read and set input controls (`atomic_cas`, `read_state(notebook_id, names=..., snapshot=...)`, `set_values(...)`).     |
| `overrides` | `SourceOverrideDriver` | Plan and rewrite defining cell source for ordinary inputs (`snapshot_kinds`, `plan(snapshot, names)`, `rewrite(...)`). |
| `values`    | `ValueReader`          | Read revision-stamped variable values and media handles (`check(reads, rules)`, `read(...)`, `read_media(...)`).       |
| `resources` | `ResourceReader`       | Find and read files referenced by notebook outputs (`references(data, mimetype, *, parent=None)`, `read_file(...)`).   |

`HostClient.read_value()`, `HostClient.read_media()`, and
`HostClient.read_file()` delegate to the resolved `values` and `resources`
drivers for the target notebook. `record()` and `discover_states()` resolve
all four slots once per notebook through `resolve_drivers()`.

`check(reads, rules)` refuses reads the reader cannot serve before anything
changes. It takes the complete `Mapping[str, ReadSpec]` of named reads and
the session's `Sequence[Rules]`, returns `None` when the reader serves them
all, and raises `HostError` otherwise. `record()` calls it once with every
named read and the session rules before its first input write, and
`marimo_export.read()` calls it with its one read, named by its variable,
before reading. A reader that serves only some transforms, such as the ones
an application declared for a view, refuses the others here, so a recording
never moves an input it would have to restore:

```python
from marimo_export.host import HostError, check_reads


class ViewValueReader:
    def __init__(self, transforms: frozenset[str]) -> None:
        self.transforms = transforms  # SHA-256 identities of declared transforms

    def check(self, reads, rules) -> None:
        check_reads(reads, rules, languages=("python",), features=("pointer",))
        for name, read in reads.items():
            if read.transform is not None and read.transform.sha256 not in self.transforms:
                raise HostError("unsupported-operation", f"Read {name!r} has an undeclared transform.")
```

`check_reads(reads, rules, *, languages=(), features=())` implements the
check for a reader that declares what it serves. `languages` names the
transform and rules languages it runs where the value lives, and `features`
names the `ReadFeature`s it serves: `"pointer"` selects inside the value with
a JSON Pointer, and `"size"` draws a figure or chart at a `Size`. It raises
`HostError("unsupported-operation")` naming the first read or rules file
that needs another language or feature, and what it needs.
`PythonScratchValueReader.check` serves Python with `"pointer"` and
`"size"`. A reader that runs no caller code passes no `languages`.

`read(notebook_id, variable_id, *, variable_name=None, revision=None, pointer="", transform=None, accept=(), size=None, rules=(), max_bytes=...)`
selects the variable and pointer, applies the `Transform`, and represents the
result with the `Rules` ahead of the default rules. Its `ValueRead.accepted`
names the accept entry that answered, which the recorder writes as the
read's `accepted`. A concrete `accepted` must equal the content's media type,
or `ValueRead` raises `HostError("invalid-response")`.

A `ResourceReader` owns the host's file conventions. The recorder passes it
the text of each selected output, recorded read, and fetched file, and reads
every path that `references(data, mimetype, *, parent=None)` returns through
`read_file(notebook_id, path, ...)`. A notebook whose `resources` slot is
empty or closed records its outputs and reads with no files.

### Resolution order and permission denial

A `HostAdapter` implements three members: `name: str`, `priority: int`, and
`bind(context: AdapterContext) -> HostDrivers`. `AdapterContext` carries
`client`, `notebook_id`, `capabilities` (`HostCapabilities(offered, permitted)`),
`snapshot` (catalog events), `marimo_version`, `notebook()`, and `drivers()`
(callable by bound drivers after binding completes). `marimo_version` is the
version the notebook's runtime record reports, or `None` while no runtime
reports one. Together with `client.name` it tells an adapter which host it
binds to.

`await resolve_drivers(client, notebook_id, *, snapshot=(), adapters=(), drivers=None, include_entry_points=True)`
assigns each slot independently:

1. Any non-`None` slot in explicit `drivers`, then `client.drivers`, wins.
2. Candidate adapters from explicit `adapters`, `client.adapters`,
   process-wide `register_adapter(...)`, and Python entry points in the
   `marimo_export.adapters` group are sorted by descending `priority`
   (preserving order on ties).
3. The built-in `MarimoAdapter` (priority `0`) always comes last.
4. Each remaining slot goes to the first adapter whose `bind(context)`
   returns a non-`None` driver for that slot.

**A closed slot stays closed.** An adapter binds a `ClosedDriver` to keep a
lower-priority adapter from serving a slot another way. One closed driver
fits any slot, and its `operation` names what it refuses:

| Closed driver                  | Bind it when                                                                                 | Each operation raises                            |
| ------------------------------ | -------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| `DeniedDriver(operation)`      | The host offers `operation` in `capabilities.offered` and the notebook withholds it.         | `HostError("forbidden", status=403)`             |
| `UnsupportedDriver(operation)` | The host has no such capability, as for a host that serves no notebook files in `resources`. | `HostError("unsupported-operation", status=501)` |

A closed driver's `check` refuses every read, and it finds no file
references. Passing it to `require_driver(driver, purpose)` raises its
refusal. An unclaimed `None` slot raises
`HostError("unsupported-operation", ...)`, and the next adapter in priority
order may claim it.

### Built-in `MarimoAdapter`

`marimo_export.host.marimo` ships the built-in `MarimoAdapter` (priority `0`)
for marimo hosts. It binds when the notebook's runtime reports a
`marimo_version`, or when the client's discovery record names the host
`marimo` before a runtime starts. On any other host it binds no slot, so a
host that runs another language never receives marimo's Python:

| Slot        | Built-in driver            | Binds when                                                                                                              |
| ----------- | -------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `inputs`    | `MarimoWidgetDriver`       | `client.editor_access` is `True` and the notebook is file-backed (uses `MarimoWidgetChannel`). `atomic_cas` is `False`. |
| `overrides` | `PythonAstOverrideDriver`  | `"notebook.edit"` is in `capabilities.permitted` (binds `DeniedDriver("notebook.edit")` when offered but withheld).     |
| `values`    | `PythonScratchValueReader` | `"runtime.execute"` is in `capabilities.permitted` (binds `DeniedDriver("runtime.execute")` when offered but withheld). |
| `resources` | `MarimoResourceReader`     | Always bound. Finds and reads `public/` and `@file/<length>-<name>` paths (`file_length(path)` validates paths).        |

`PythonScratchValueReader` runs the packaged
[runtime value read program](../read-program) through `runtime.execute`,
verifies variable revisions across slices, and returns large or Arrow media
as a `MediaHandle` served from client-held memory while the revision remains
current. Its `check` compiles every transform and rules source and raises
`HostError("invalid-request")` with status 400 naming the file and line of a
syntax error, so a recording refuses the source before any input changes. A
read with a transform or caller rules runs the whole read twice in one
scratch execution, loading the rules again for the second run, and raises
`HostError("nondeterministic")` with status 409 naming the transform or
rules files when the bytes differ. It runs the transform and rules for
every slice, and raises the same error when two slices of one revision
disagree, apart from the `conflict` a changed revision raises. When a
representation exceeds `max_bytes`, it tries the next accepted type. When
none fits, it raises `HostError("too-large")` with status 413 and a
`problem` that lists the `available` types and a `fix`. A transform or
caller rule that raises fails the read with `HostError("read-failed")` and
status 500, naming the source file and line, before any later accepted
type.

`MarimoWidgetDriver` resolves controls from their rendered HTML, reads their Python values through the notebook's resolved `ValueReader`, and
sends updates over a `WidgetChannel` (`MarimoWidgetChannel` for marimo's
editor kiosk, or a custom channel supplied by another adapter).

### Writing and registering a custom adapter

Any external Host Protocol v1 server or application can plug its own native
value reads, atomic compare-and-set input writes, source overrides, or
resource reads into `marimo-export` without modifying `marimo-export`:

```python
from collections.abc import Iterable, Mapping, Sequence

from marimo_export.host import (
    AdapterContext,
    DeniedDriver,
    HostClient,
    HostDrivers,
    MediaHandle,
    Revision,
    UnsupportedDriver,
    ValueMedia,
    ValueRead,
    check_reads,
    register_adapter,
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
            # Keep MarimoAdapter from falling back to runtime.execute.
            values = DeniedDriver(CUSTOM_VALUE_OP)
        else:
            values = None
        # This host serves no notebook files.
        return HostDrivers(values=values, resources=UnsupportedDriver("notebook files"))
```

Register an adapter in any of three ways:

- **Per call or client:** pass `adapters=(ExampleHostAdapter(),)` to
  `HostClient`, `connect_host()`, `open_host()`, `record_notebook()`,
  `RecordingPlan.record()`, `record()`, or `discover_states()`.
- **Process-wide:** call `register_adapter(ExampleHostAdapter())` (inspect
  with `registered_adapters()`, remove with `unregister_adapter(name)`).
- **Automatic package discovery:** expose a Python entry point in
  `pyproject.toml`:

```toml
[project.entry-points."marimo_export.adapters"]
example_host = "example_host.adapter:ExampleHostAdapter"
```

When a custom `InputDriver` performs server-side revision compare-and-set in
one step, set `atomic_cas = True` and validate `expected` (`InputSnapshot`
with `controls`, `values`, `runtime_id`, `revisions`, and `held`) inside
`set_values(...)`, raising `HostError("conflict", ...)` without modifying
the control when the revision is stale. Call `submitted()` at most once
whenever the write may have reached the runtime. Use `validate_widget_request()`
if your channel accepts `set_values`, `invoke`, or `model` widget requests,
and store connection-scoped state (such as caches or idempotency receipts)
on `client.shared(key, factory)` so `client.aclose()` closes it cleanly.

## Values, media, and files

Browser notebook hosts can execute the same
[runtime value read program](../read-program) through `runtime.execute`.

`await host.read_value(notebook, variable_id, *, variable_name=None, revision=None, pointer="", transform=None, accept=(), size=None, rules=(), max_bytes=64 << 20)`
calls the notebook's resolved `ValueReader` and returns a `ValueRead` with
the variable ID, `Revision(execution_id, update)`, content, and `accepted`,
the accept entry that produced the content: its media type for data, or
`*/*` for the display form. Find the
current variable ID in the notebook stream. Pass a
[JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) to select a field
or index, a [`Transform`](values#transform), and accepted media types in
preference order. An empty list or `*/*` requests the display form. To read
by variable name and receive verified bytes, use
[`marimo_export.read()`](../python-api#read-a-live-value).

A value with no representation in the accepted types raises
`HostError("not-acceptable")` with status 406 whose `problem` carries
`type`, `title`, `status`, and `detail`, plus `path`, the JSON Pointer of the
failing item, `value_type`, `accept`, `available` media types, and `fix`, the
accept entry, rule, or transform that answers the read. The
[recording specification](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md#read-problems)
lists which statuses a recorder keeps as read problems.

`ValueMedia.decoded()` returns the bytes of inline media.

Inline `ValueMedia` supplies `mimetype`, `data`, and optional `width` /
`height`. A `MediaHandle` supplies `media_id`, `mimetype`, `size`, and
optional `width` / `height`. Call
`await host.read_media(notebook, handle, *, max_bytes=64 << 20)` while the
variable revision is current. Both value reads and media reads default to
64 MiB. Copy the bytes before changing state when retaining them.

`await host.read_file(notebook, path, *, max_bytes=64 << 20, read_timeout=None)`
calls the notebook's resolved `ResourceReader` and returns `(content_type, bytes)`
for files referenced by outputs, such as `public/<path>` or marimo virtual
files `@file/<length>-<name>`. `file_length(path)` returns the declared
length of a virtual file path, `None` for a `public/` path, and raises
`ValueError` for any other path.

## Errors

A protocol, driver, or transport failure raises `HostError`. Its `code`
identifies the problem, `status` carries the HTTP status when the host
returned one, and `problem` carries the host's RFC 9457 problem details when
it sent them, every member included, such as the `available` media types of
a `not-acceptable` problem. With a `problem`, `status` equals the problem's
`status`.

```python
from marimo_export.host import HostError

try:
    result = await host.read_value(notebook, variable_id, accept=("application/json",))
except HostError as error:
    if error.code != "not-acceptable":
        raise
```

When the host answers with a problem of type `urn:marimo:problem:<slug>`,
`code` is `<slug>`. Other failed HTTP statuses map to `invalid-request`
(400), `unauthorized` (401), `forbidden` (403), `not-found` (404),
`not-acceptable` (406), `conflict` (409), `too-large` (413),
`unsupported-operation` (501), or `host-error`. `problem` keeps the host's
own `type` either way.

| Code                    | Raised when                                                                                                                                                              |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `unsupported-protocol`  | The host serves no v1 catalog, or an owned host publishes a discovery record for another protocol version.                                                               |
| `no-host-record`        | An owned host exits or reaches `startup_timeout` before publishing its discovery record.                                                                                 |
| `unauthorized`          | The host or editor rejects the credential.                                                                                                                               |
| `forbidden`             | The host offers an operation that the notebook does not permit (including via a `DeniedDriver`), or ordinary overrides target a borrowed notebook.                       |
| `unsupported-operation` | No bound adapter claims the required driver slot, an `UnsupportedDriver` closes it, the bound reader's `check` refuses a read, or the host does not offer the operation. |
| `not-found`             | The host has no such notebook, variable, media handle, file, or record.                                                                                                  |
| `not-acceptable`        | A value has no representation in the accepted media types (status 406).                                                                                                  |
| `conflict`              | A notebook, cell, variable, or control changed between observations, an atomic CAS check failed, or a key names another write.                                           |
| `stale`                 | The host no longer retains the run or runtime the client follows.                                                                                                        |
| `reset`                 | The host resets a snapshot or run stream.                                                                                                                                |
| `no-runtime`            | The operation needs a running notebook runtime.                                                                                                                          |
| `runtime-changed`       | The runtime that accepted earlier work was replaced.                                                                                                                     |
| `run-failed`            | A run completes without success, including a cancelled run.                                                                                                              |
| `timeout`               | A host call exceeds `timeout`, or an owned host serves no catalog within `startup_timeout`.                                                                              |
| `connection-failed`     | The connection fails, or the host ends a stream before the awaited record.                                                                                               |
| `closed`                | The client or its widget channel is closed.                                                                                                                              |
| `too-large`             | A response, event, snapshot, value, media read, or file exceeds its byte limit.                                                                                          |
| `invalid-response`      | The host returns data outside the protocol, such as an invalid record or a media type the request did not accept.                                                        |
| `invalid-request`       | A widget request has invalid fields or a request key that is empty, longer than 256 characters, non-ASCII, or unprintable, or transform or rules source does not load.   |
| `nondeterministic`      | A value read's transform, rules, or representation returned different bytes for the same variable revision (status 409).                                                 |
| `read-failed`           | A value read's transform, caller rule, or pointer step raised, or the host could not run the read (status 500).                                                          |
| `invalid-control`       | A named variable holds no recordable control, a control rejects the value, or a control domain is invalid.                                                               |
| `value-rejected`        | A control does not settle at the written value.                                                                                                                          |
| `busy`                  | `MarimoWidgetChannel` already holds 4,096 kiosk write receipts (each kept for five minutes after submission).                                                            |
| `uncertain`             | A retry reuses the key of a `MarimoWidgetChannel` kiosk write whose outcome is unknown.                                                                                  |
| `host-error`            | The host returns any other failed HTTP status.                                                                                                                           |

The [recorder](../recorder) raises `HostError` with these additional codes.

| Code              | Raised when                                                                                                                                                                        |
| ----------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `invalid-input`   | An ordinary input has no single live binding from a cell that succeeded at its visible source, holds a value outside portable JSON, or is assigned in the cell's final expression. |
| `too-many-states` | A discovered control domain or matrix exceeds `max_states`.                                                                                                                        |
| `invalid-file`    | A recorded output names a malformed notebook file or a file outside the notebook's `public/` directory.                                                                            |
| `sensitive-input` | A recorded output contains a password control.                                                                                                                                     |
| `unreachable`     | The host closes the recording snapshot before `ready`.                                                                                                                             |
