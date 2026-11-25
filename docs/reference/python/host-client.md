---
title: Python host client
description: Discover or start a local marimo host, run notebook cells, and read values and controls over HTTP.
---

# Python host client

Use `marimo_export.host` to drive a local notebook over marimo's
[host protocol](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md).
Install `marimo-export` in the client environment and put the
[marimo executable](../compatibility#python-and-marimo) on the client's
`PATH` to start a host.

This example opens the [quickstart notebook](../../guide/getting-started#create-the-notebook),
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
        data = await host.read_media(notebook, media) if isinstance(media, MediaHandle) else media.data
        print(json.loads(data))


asyncio.run(main())
```

The quickstart's slider starts at 7, so the program prints `7`.

### Files and directories

`open_host(path)` yields `(host, notebook_ids)`. A file yields one ID. A
directory yields the IDs in marimo's startup catalog, including notebooks
in subdirectories. An indexed empty directory yields an empty tuple. If
marimo marks the project index as partial, the tuple contains the notebooks
it discovered. Use the catalog stream to observe subsequent changes.

```python
from pathlib import Path
from marimo_export.host import open_host

async with open_host("reports") as (host, notebook_ids):
    selected = await host.resolve(Path("reports/monthly/revenue.py"))
    if selected in notebook_ids:
        await host.start(selected)
```

By default, the process serves a private copy of the project. For a file,
the project root is its parent directory. The context closes the client,
stops the processes it launched, and removes the copy on exit.
Use `copy=False` to open the author's project for interactive editing.
Edits in that editor reach the authored files. Recording ordinary input
overrides requires a notebook in a private copy.

### Copy policy and preflight

A private copy links marimo's default computation cache to the author's cache.
Set `share_cache=False` to start with a fresh cache for every notebook in the copy.
The host removes these caches on exit. This option requires `copy=True`.

The copy links Python virtual environments (identified by `pyvenv.cfg`) and
conda environments (identified by `conda-meta/`). A launcher such as
`command=("uv", "run", "marimo")`
can use the project's existing environment. Links to external data retain
their targets. Writes through those links reach the original files.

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
copy-on-write clones consume zero budget. A pattern with no slash matches names at any depth. A pattern with a
slash matches a path relative to the project root. For example,
`./draft.md` excludes the root draft and `**` matches zero or more
directory components.
Excluded directories are skipped with their contents.

Preflight raises `CopyLimitError` as soon as the running total exceeds
`limit`. Its `path` is the project root, `size` is the bytes required
through the file that crossed the budget, and `limit` is the budget.
`open_host` enforces `copy_limit` while copying, including changes since
preflight. Notebook code retains the host process's filesystem and network
access.

### Launch options

`arguments` supplies additional `marimo edit` arguments, such as
`("--sandbox",)` to use marimo's [sandbox](https://docs.marimo.io/guides/package_management/environments/).
The launcher supplies the loopback address, port and access token.
`environment` supplies the complete child environment. Its `PATH`
selects the command executable, and its state directory supplies the host's
discovery record. Pass `key_factory` to identify the yielded client's
requests and attachments. `startup_timeout` allows 60 seconds by default for the
launched process to publish its record and serve its catalog. The yielded client
uses `timeout` for host calls (30 seconds by default). Raise it for value reads
queued behind long cell runs. Startup failures include a bounded tail of the
child's stdout and stderr, with credentials redacted. A child exit before
discovery or a discovery deadline raises `HostError` with code
`no-host-record`. A catalog deadline after discovery uses code `timeout`.

### Cell caching

`open_host()` leaves automatic cell caching to the notebook and marimo
configuration. marimo's default is off. To opt in for one owned host, use
`open_host("report.py", cache_cells=True)`. To opt in for this notebook's
hosts, add the following to its [inline script metadata](https://peps.python.org/pep-0723/):

```python
# /// script
# [tool.marimo.runtime]
# cache_cells = true
# ///
```

Later hosts reuse computations through the linked cache directory. When
`PYTHONPYCACHEPREFIX` is set, the launcher uses the author's mirrored cache
directory and resolves a relative prefix from the authored project root.
The copy's bytecode and session state stay in the temporary directory for
that launch.

In marimo 0.26.0, restoring a cached matplotlib figure can leave later
cells with a missing `marimo._output.mpl` error. A slider defined by one
of those cells then appears missing during recording. Use
`open_host("report.py", cache_cells=False)` for affected notebooks.

## Connect to an existing host

`discover_hosts()` returns local `HostRecord` objects with a validated
process identity, API URL, and bearer token. Pass the chosen record to
`HostClient.from_record(record)` and enter the client with `async with`.
`await host.resolve(path)` returns the notebook ID for a path in that
host's catalog, or `None`. Closing this client releases its connections.
The host and runtime belong to the application that started them.

For configured connections, construct
`HostClient(api_url, token, *, access_token=None, timeout=30.0)`.
Pass the host API URL, including its base path, and its bearer token.
The separate `access_token` grants access to the local marimo editor and
enables widget operations on a plain marimo host. Keep both tokens out of
logs and URLs.

## Runs and events

| Operation                                              | Result                                                                                                                                           |
| ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| `await host.start(notebook)`                           | Starts the runtime and waits for its ready record.                                                                                               |
| `await host.run_cells(notebook)`                       | Runs the document's cells with their observed etags and waits for a successful run.                                                              |
| `await host.run(notebook, cells)`                      | Submits selected cells by ID, optionally with their etags, and returns the accepted run.                                                         |
| `await host.execute(notebook, code)`                   | Submits scratch Python against current notebook values and returns the accepted run. The code can mutate objects shared with the notebook.       |
| `await host.follow_run(notebook, run_id)`              | Waits for the completed run record, including its outcome.                                                                                       |
| `await host.cancel(notebook, run_id)`                  | Requests cancellation of the identified run.                                                                                                     |
| `await host.edit(notebook, changes)`                   | Submits a host-protocol document edit.                                                                                                           |
| `await host.stop(notebook)`                            | Requests runtime shutdown.                                                                                                                       |
| `await host.emit(notebook, event_type, data, key=...)` | Publishes a namespaced custom event when the notebook grants `notebook.emit`. Custom events appear in the live stream and replay while retained. |

`await host.snapshot(notebook, kinds=(...))` returns the initial records
through `ready`. Use `async with host.events(notebook, kinds=(...)) as events`
and `async for event in events` for a continuing stream. Omit the notebook
ID for the host catalog. `HostEvent.kind` identifies the event, `.data`
contains its protocol envelope, and `.id` is its opaque resume cursor.
`snapshot(max_bytes=...)` accepts up to 128 MiB of retained records by
default. `events(max_event_bytes=...)` accepts up to 40 MiB per event by
default. Raise the corresponding limit when an output carries a large inline
image or other representation.
Pass it as `cursor=` to resume. A `reset` asks the client to rebuild its
view from a fresh snapshot. Subscribe before submitting work when every
intermediate event matters. Each notebook stream supplies a
`Marimo-Attachment-Identity`. Set that header explicitly to identify a
particular client, or supply a `key_factory` to `HostClient` to choose
the default identities and mutation keys.

## Forward a host request

A gateway can stream the upstream status, headers, and response body with
`async with host.forward(method, path, params=..., headers=..., body=...) as response`.
The yielded [HTTPX response](https://www.python-httpx.org/async/#streaming-responses)
also carries error statuses returned by the host. Pass a route relative to the
host API and optional body bytes. Query parameters and headers accept a
mapping or a sequence of pairs. For a marimo editor route, pass
`editor=True` with editor access configured on the client. The client
selects the credential for the target API.

Use `response()` when a failed HTTP status should raise `HostError`.
Use `request()` for a checked request that decodes a JSON object.

## Values, media and controls

Browser notebook hosts can use the same [runtime value read program](../read-program).

`await host.capabilities(notebook)` distinguishes operations the host offers,
operations it serves for this notebook, and operations the client can emulate.
Use `await host.require(notebook, operations)` before work that depends on
a particular set. By default `open_host()` requires `runtime.start` and
`runtime.run` before yielding the client. Override that list with
`required_operations=`. A client with editor credentials can discover
widget support on a file-backed notebook before starting its runtime.
Start the runtime before reading widget state or sending writes. If the host offers an operation but withholds it for
this notebook, the client respects that permission. Emulated reads require
permission to run scratch Python. Formatting a value can execute the value's own Python code.

`read_value(notebook, variable_id, *, pointer="", accept=(), size=None, max_bytes=64 << 20)`
returns a `ValueRead` with the variable's revision and its content.
Find the current variable ID in the notebook stream. Pass a
[JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) to select a field
or index. List accepted media types in order of preference. An empty list
requests the notebook's native rendering.

Inline `ValueMedia` supplies `mimetype` and `data`. A `MediaHandle`
supplies `mimetype`, `size`, and an opaque ID. Use
`await host.read_media(notebook, handle)` to fetch the bytes while the
variable revision is current. Both value reads and media downloads default to
64 MiB of representation bytes. For a larger table, pass the same
`max_bytes` to both calls. For example, requesting
`application/vnd.apache.arrow.stream` for a table yields an
[Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format).
Copy the bytes before changing state if the application needs to retain them.

`await host.widgets.discover(notebook)` finds named variables with recognized
control types. Pass `names=("days",)` to resolve a particular control. Each
`Control` carries the name, runtime object ID, initial frontend value, and
any domain the client recognizes. `await host.widgets.read(notebook)`
returns the runtime ID, current frontend values, and open widget models.
With the quickstart host still open, set its slider to 14.

```python
state = await host.widgets.set_values(notebook, {"days": 14}, key="report-days-14")
```

`set_values()` resolves the named controls, sends their frontend values,
waits for notebook work, and checks the resulting control values. It
requires widget reads and writes plus variable reads. On a plain marimo host
the client queues scratch execution after the control update. On a host
with scoped value-read permission, it checks the observed revisions and
runtime state after the write. Choose an idempotency key for each distinct write and reuse it
when retrying that write. A lower-level `widgets.send(notebook, request,
key=...)` returns the runtime's acknowledgement. Applications can use it
for control values, model messages, and widget function calls. To receive
a function result on a plain marimo host, subscribe to notebook events of
kind `marimo` before sending the request and match the function call ID to its key.

A protocol or transport failure raises `HostError`, whose `code` identifies
the problem and whose `status` carries the HTTP status when available.
