---
title: Record notebook states
description: Drive a host client through selected inputs and publish a verified notebook recording.
---

# Record notebook states

`marimo_export.recorder.record()` takes an initialized [host client](python/host-client),
a notebook ID, and a destination directory. With the
[quickstart notebook](../guide/getting-started#create-the-notebook), this records its
cell outputs and a JSON read named `days` for two slider values.

```python
import asyncio
import json

from marimo_export import StateSpace
from marimo_export.host import open_host
from marimo_export.recorder import ReadSpec, record


async def main():
    async with open_host("report.py") as (host, (notebook,)):
        await host.start(notebook)
        await host.run_cells(notebook)
        result = await record(
            host,
            notebook,
            "report-recording",
            states=StateSpace(
                default_state="weekly",
                states={"weekly": {"days": 7}, "monthly": {"days": 30}},
            ),
            reads={"days": ReadSpec("summary", pointer="/days", accept=("application/json",))},
        )

    read = result.state("monthly").reads["days"]
    print(json.loads(result.media(read.media)))


asyncio.run(main())
```

The program prints `30`. A book that needs the rendered cells can omit
`reads` and use the state's notebook events. The destination contains
[`recording.json`, state documents, and media](recording). The recorder
verifies these files in a staging directory and restores the notebook's
inputs before it publishes the directory. Pass `replace=True` to replace
an existing destination. Its parent directory must exist. A
`RecordingPublicationWarning` reports parent-directory sync or retired-directory
cleanup failures after a successful publication.

To keep particular cells' displayed results, pass `outputs=("cell-id", ...)`
using IDs from the document snapshot. The default `outputs="all"` keeps every
authored cell's output and console. With `outputs=()`, the recording keeps
the structural snapshot and the declared reads. Selection applies to output
and console records, including media files referenced by those records.

For large tables or snapshots, pass `limits=RecordingLimits(...)` from
`marimo_export.recording`. The recorder uses the member budget when fetching
value and file bytes, the manifest budget for the index, and the total budget
for distinct state and media files. Use corresponding limits to reopen the
recording. See [Recording limits](recording) for the defaults.

## Selecting inputs

`states=None` captures the current notebook once as `default`. A
`StateSpace` accepts named rows and Cartesian matrices. Omitted inputs in
a sparse row take their values from the captured baseline. Rows with
equal complete vectors share one state and keep their names as aliases.

Use `await discover_states(host, notebook, names=("days",), max_states=40)`
to build a state space from the finite domain that a control exposes. The
limit bounds the product of the selected domains. Widget inputs use
frontend values, including the list representation for dropdowns.

For an ordinary Python input, pass `ordinary=("threshold",)` and
declare its values in the same state space. The recorder resolves the defining cell through
the variable’s current execution. Ordinary overrides edit the defining cell on the private
copy created by `open_host()`. The recorder guards edits with cell etags
and reruns affected cells. Conflicting external edits can prevent restoration.
Use a dedicated host for state exploration.

## Reads, snapshots, and files

`ReadSpec(variable, pointer="", accept=())` selects a variable, an optional
[JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901), and ordered media
types. An empty `accept` requests the notebook's own rendering. Each read
keeps the accepted representation and its variable revision.

By default, a missing variable or a failed read stops publication.
With `record_read_problems=True`, each state can keep successful reads
alongside reported pointer, request, or representation problems in
`state.read_problems`. A variable with no binding in that state has no
entry in either map. Budget, authorization, transport, media retrieval, and
snapshot consistency failures still stop publication.

The state includes the settled authored cell executions with their retained
outputs and console. A cell that stopped or failed retains the outcome the
host reported. A cache restore can omit console text. Cell source is withheld
by default. Pass `include_code=True` to retain source that the host exposes.
Rendered output and variable values can themselves reveal source or other
notebook data.

`widgets=None` records the widget snapshot when the host serves or emulates
that operation. `widgets=True` requires it. Inputs bound to controls always
need widget reads to verify the captured state. The recorder checks required
operations before applying inputs and checks for changed data during
capture. Keep the host connected through the complete operation.

## Application extensions

Use `extend_state=` to attach application data to each captured state.
The asynchronous callback receives an `ExtensionContext` with the complete
`inputs` and the state's notebook and read records in `state`. Its `media()`
method stores bytes by digest and returns a media reference.

```python
from marimo_export.recording import Extension


async def report_label(context):
    days = context.inputs["days"]
    label = context.media(f"{days} days".encode("utf-8"), "text/plain")
    return {
        "org.example.report": Extension(data={"version": 1}, media={"label": label}),
    }
```

Pass `extend_state=report_label` to the `record()` call above.
`result.state("monthly").extensions["org.example.report"].media["label"]`
identifies the bytes `b"30 days"`. An application can await its own render
service inside the callback. A callback failure fails publication. The
`extensions=` argument supplies manifest-level extension records.
