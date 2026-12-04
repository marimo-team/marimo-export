---
title: "Python API"
description: "Record a file or running host, then open and verify a notebook recording in Python."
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
