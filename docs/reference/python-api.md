---
title: "Python API"
description: "Record a file or running host, read a live value, then open and verify a notebook recording in Python."
---

# Python API

```python
import asyncio

from marimo_export import RecordingPlan, record_notebook

plan = RecordingPlan.from_file("report.plan.yaml")
report = asyncio.run(record_notebook("report.py", "dist/report", plan=plan))
print(report.state("monthly").read("summary").json())
```

With the [quickstart files](../guide/getting-started) and an existing
`dist/` directory, this prints `{'days': 30, 'label': 'Last 30 days'}`.
In an async application, use `await record_notebook(...)` directly.

## `record_notebook()`

```python
async def record_notebook(
    notebook,
    destination,
    *,
    plan=None,
    replace=False,
    adapters=(),
    drivers=None,
    **launch: Unpack[LaunchOptions],
) -> Recording: ...
```

Starts a local host on a private copy of the notebook, starts its runtime,
executes the cells, applies the plan, and closes the host after recording.
The returned `Recording` reads the verified files. Omit `plan` to record the
current notebook once. Closing the host discards the copy, so the recorder
leaves the copy's inputs at the last recorded state.

`launch` takes the [launch options](python/host-client#launchers-and-launch-options)
of `open_host()`: `launcher`, `environment`, `share_cache`, `copy_limit`,
`exclude`, `startup_timeout`, and `timeout`. Host requests time out after
60 seconds unless `timeout` is given. By default, `launcher` is
`MarimoLauncher()` from `marimo_export.host.marimo`. Pass
`launcher=MarimoLauncher(command=..., arguments=..., cache_cells=...)` when
the notebook's marimo executable lives outside the client's environment or
needs an explicit cell-cache policy, or pass a `SubprocessLauncher` or custom
`HostLauncher` for another Host Protocol v1 server. Pass `adapters` or
`drivers` to customize capability binding for the launched host.

## `RecordingPlan`

`RecordingPlan.from_file(path)` loads a [JSON or YAML plan](recording-plan).
Construct a plan in Python with keyword arguments `states` (a `StateSpace`),
`reads` (a mapping of names to `ReadSpec`), `rules` (a sequence of
[`Rules`](python/values#rules) for every read), `outputs`, `ordinary`,
`widgets`, `include_code`, and `limits`. To record an initialized host, call
`await plan.record(host, notebook_id, destination, replace=False, restore=True, adapters=(), drivers=None)`.
Pass `restore=False` only when you close the host after recording, as
[Restoring inputs](recorder#restoring-inputs) describes.

For a per-state application callback or programmatic discovery, use
[`record()` and `discover_states()`](recorder). For host discovery, streams,
launchers, capability adapters, notebook edits, and value reads, see
[Host client](python/host-client).

## Read a live value

```python
from marimo_export import ReadSpec, Rules, Transform, read

spec = ReadSpec("orders", transform=Transform("lambda orders: orders[-5:]"), accept=("application/json",))
info, media = await read(host, notebook_id, spec, rules=[Rules.from_file("rules.py")])
print(info.revision, media.json())
```

```python
async def read(
    host: HostClient,
    notebook_id: str,
    spec: ReadSpec,
    *,
    rules: Sequence[Rules] = (),
    drivers: HostDrivers | None = None,
    max_bytes: int = 64 * 1024 * 1024,
) -> tuple[ReadInfo, MediaValue]: ...
```

Answers `spec` from the notebook's current value with the same `ReadInfo`
and `MediaValue` types a recording returns for a named read. The read finds
the variable by name, selects its pointer, applies the transform where the
value lives, and represents the result with `rules` ahead of the default
rules. `drivers` overrides the adapters' drivers, as in `record()`.

`ReadSpec(variable, pointer="", transform=None, accept=(), size=None)`, from
`marimo_export` or `marimo_export.values`, describes one read. A [`Transform`](python/values#transform) is Python source
applied after the pointer. `accept` lists media types in preference order.
A concrete type asks for data, and an empty `accept` or `*/*` asks for the
display form.

A missing variable raises `HostError("not-found")`. The bound value reader's
[`check`](python/host-client#capability-adapters-and-drivers) refuses a read it cannot serve
before the read runs, such as a transform in a language it does not run,
with `HostError("unsupported-operation")`, or transform or rules source that
does not compile, with `HostError("invalid-request")`. A value with no
representation in the accepted types raises `HostError("not-acceptable")`
with status 406, whose `problem` names the failing `path`, `value_type`,
`accept`, `available` media types, and the `fix` to add, such as
`rules.data("shop.models:Owner", lambda value: {"name": value.name})`. A
transform or caller rule that raises raises `HostError("read-failed")` with
status 500, and one that gives different bytes on a second run raises
`HostError("nondeterministic")` with status 409.
`marimo-export read` wraps this function on the
[command line](cli#read).

`info.accepted` names the `accept` entry that answered: a concrete type for
data, or `*/*` for the display form. `info.transform` holds the transform's
`SourceInfo(language, sha256)`, or `None`. `is_text(media_type)` returns
whether media of a type is UTF-8 text, so a consumer can choose between
`media.text()` and `media.bytes`.

## `ExportOperation`

Use an `ExportOperation` from `marimo_export.operation` to follow a recording
while it runs. This example uses the quickstart notebook and plan with a
fresh destination.

```python
import asyncio

from marimo_export import RecordingPlan, record_notebook
from marimo_export.operation import ExportOperation


async def main():
    operation = ExportOperation()
    plan = RecordingPlan.from_file("report.plan.yaml")
    async with operation.subscribe() as updates:
        task = asyncio.create_task(
            operation.run(lambda: record_notebook("report.py", "dist/observed", plan=plan))
        )
        async for snapshot in updates:
            if snapshot.total is not None:
                print(snapshot.phase, snapshot.completed, "/", snapshot.total)
        recording = await task
    print(operation.snapshot.outcome, recording.default_state)


asyncio.run(main())
```

The final line is `succeeded weekly`. Each `ExportSnapshot` describes the
whole operation. The recorder counts a state once it has revalidated and
staged it. Check `publication` to learn whether the destination was
installed and `restoration` to learn what happened to the notebook inputs.
A caller can receive a cancellation or exception after commit. If
`publication` is `committed` or `committed_with_warnings`, the destination
already contains the new recording.
`state`, `host`, and `read_failures` name the state, host records, and
named reads behind the latest change.
Use `snapshot.wire()` for the versioned fields in the [CLI event stream](cli#progress-events).
The [operation v1 schema](https://github.com/marimo-team/marimo-export/blob/main/protocols/operation/operation.v1.json)
validates that object.

`run(work)` awaits the supplied callable once and returns its result or
raises its exception. Wrap one call to `record_notebook()`, `plan.record()`,
or `record()` per operation. To request cancellation, call
`operation.cancel()` on the event loop thread and await the running task.
An operation stopped by this request raises `marimo_export.errors.ExportCancelled`
after applicable restoration and cleanup.

Leaving `subscribe()` releases that subscription. Subscribe again on the
same operation to read its current snapshot. Each subscriber buffers up to
`limit` snapshots (default 64). A gap in `sequence` means the reader fell
behind and can resume with the latest snapshot. A subscription opened after
completion yields the terminal snapshot and ends.

## `open_recording()`

```python
from marimo_export import open_recording

report = open_recording("dist/report")
report.verify()
monthly = report.state({"days": 30})
summary = monthly.read("summary")
print(summary.json())
```

Opening reads `recording.json` and returns a `Recording`. `state(selection)`
accepts `None` (the default state), an alias string, or a complete input
vector mapping, validates the state document, and returns a `State`.
`State.read(name)` returns a verified `MediaValue` with `.bytes`, `.mimetype`,
`.size`, `.text()`, and `.json()`. `State.read(name, accept=["application/json"])`
returns it only when the recorded answer matches an entry, and raises
`RecordingError(code="not_acceptable")` with `.available` otherwise.
[`negotiate(accept, offers)`](python/values#negotiate) makes the same choice
over a list of `accepted` entries. `verify()` checks the complete referenced
recording. The [recording reader reference](recording) covers states,
snapshots, files, extensions, budgets, and `RecordingError` codes.
