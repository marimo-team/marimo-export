---
title: "Python API"
description: "Record a file or running host, then open and verify a notebook recording in Python."
---

# Python API

```python
import asyncio
import json

from marimo_export import RecordingPlan, record_notebook

plan = RecordingPlan.from_file("report.plan.yaml")
report = asyncio.run(record_notebook("report.py", "dist/report", plan=plan))
print(json.loads(report.media(report.state("monthly").reads["summary"].media)))
```

With the [quickstart files](../guide/getting-started) and an existing
`dist/` directory, this prints `{'days': 30, 'label': 'Last 30 days'}`.
In an async application, use `await record_notebook(...)` directly.

## `record_notebook()`

```python
async def record_notebook(
    notebook, destination, *, plan=None, command=("marimo",),
    startup_timeout=60.0, timeout=60.0, cache_cells=None, replace=False,
) -> Recording: ...
```

Starts a local host on a private copy of the notebook, starts its runtime,
executes the cells, applies the plan, and closes the host after recording.
The returned `Recording` reads the verified files. Omit `plan` to record the
current notebook once. Supply a command argv if the notebook's marimo
executable lives outside the client's environment. The host uses its
configured cache policy unless `cache_cells` explicitly enables or disables it.

## `RecordingPlan`

`RecordingPlan.from_file(path)` loads a [JSON or YAML plan](recording-plan).
Construct a plan in Python with keyword arguments `states` (a `StateSpace`),
`reads` (a mapping of names to `ReadSpec`), `outputs`, `ordinary`, `widgets`,
`include_code`, and `limits`. To record an initialized host, call
`await plan.record(host, notebook_id, destination, replace=False)`.

For a per-state application callback or programmatic discovery, use
[`record()` and `discover_states()`](recorder). For host discovery, streams,
notebook edits, value reads, and control writes, see [Host client](python/host-client).

## `open_recording()`

```python
from marimo_export import open_recording

report = open_recording("dist/report")
report.verify()
monthly = report.resolve({"days": 30})
summary_bytes = report.media(monthly.reads["summary"].media)
```

Opening reads the manifest. `state(alias)` and `resolve(complete_inputs)` read
and validate the chosen state. `media(ref)` returns verified bytes.
`verify()` checks the complete referenced recording. The [recording reader
reference](recording) covers the manifest, extensions, budgets, and errors.
