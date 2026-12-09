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

from marimo_export import StateSpace
from marimo_export.host import open_host
from marimo_export import ReadSpec
from marimo_export.recorder import record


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

    print(result.state("monthly").read("days").json())


asyncio.run(main())
```

The program prints `30`. A book that needs the rendered cells can omit
`reads` and use `state.snapshot().events`. The destination contains
[`recording.json`, state documents, and media](recording). The recorder
verifies these files in a staging directory and
[restores the notebook's inputs](#restoring-inputs) before it publishes the
directory. Pass `replace=True` to replace an existing destination. Its
parent directory must exist. A
`RecordingPublicationWarning` reports parent-directory sync or retired-directory
cleanup failures after a successful publication.

Inputs, ordinary overrides, value reads, and referenced files go through the
drivers resolved by `resolve_drivers()`. Pass `adapters=()` or `drivers=None`
to `record()` or `discover_states()` to override driver resolution for one
call. The bound `ResourceReader` finds the files that outputs and reads
reference. A host with no resource reader records them without files.

To keep particular cells' displayed results, pass `outputs=("cell-id", ...)`
using IDs from the document snapshot. The default `outputs="all"` keeps every
authored cell's output and console. With `outputs=()`, the recording keeps
the structural snapshot and the declared reads. Selection applies to output
and console records, including media files referenced by those records.

For large tables or snapshots, pass `limits=RecordingLimits(...)` from
`marimo_export`. The recorder uses the member budget when fetching value and
file bytes, the manifest budget for the index, and the total budget for
distinct state and media files. Use corresponding limits to reopen the
recording. See [Read larger recordings](recording#read-larger-recordings)
for the defaults.

## Selecting inputs

`states=None` captures the current notebook once as `default`. A
`StateSpace` accepts named rows and Cartesian matrices. Omitted inputs in
a sparse row take their values from the captured baseline. Rows with
equal complete vectors share one state and keep their names as aliases.
The recorder captures the state that equals the baseline first, before it
changes an input, then the other states in state-space order.
`recording.json` lists every state in state-space order.

Use `await discover_states(host, notebook, names=("days",), max_states=40)`
to build a state space from the finite domain that the notebook's resolved
`InputDriver` exposes. The limit bounds the product of the selected domains.
Widget inputs use frontend values, including the list representation for
dropdowns.

The baseline value of a control is the value its Python object holds, in
the frontend's format. A write sets both, so a control that a client has set
holds its frontend value. A rerun recreates a control at its constructor
value while the frontend can still show a value set on the prior instance,
and a view of another element, such as `s = arr[0]`, holds that element's
value. For a control no client has set since its creation, `MarimoWidgetDriver`
reads the value through the notebook's resolved `ValueReader`: `value` for a
slider, number, checkbox, or switch, and `selected_key` for a dropdown. When
the host refuses that read (for example, a host with scoped value-read grants
that exclude the control) or cannot represent the value as one the control
accepts, and for a radio, which has no such attribute, the driver uses the
constructor value if the frontend shows it. A server error or a lost
connection during the read fails the recording, as any other failed request
does. If the frontend shows another value, a declared control raises
`HostError` that names it. Set the control once, or grant the read. An
undeclared control in that state is left out of restoration.
`discover_states()` takes its default row the same way and leaves such a
control out of an automatic state space.

Without that read, a never-set control whose frontend shows its constructor
value is recorded at that value. This is wrong only for a view whose parent
element another client set directly.

For an ordinary Python input, pass `ordinary=("threshold",)` and declare its
values in the same state space. The recorder plans and rewrites defining
cells through the resolved `SourceOverrideDriver` (defaulting to
`PythonAstOverrideDriver` on marimo hosts) on the private copy owned by
`open_host()`. The recorder guards edits with cell etags and reruns affected
cells. Conflicting external edits can prevent restoration. Use a dedicated
host for state exploration.

## Restoring inputs

After the last state, `record()` returns the inputs it changed to the
captured baseline. It first restores and reruns the defining cells of
ordinary inputs, then the controls it wrote, then the controls that its
runs and writes recreated. That includes a control the state space does not
declare, such as a slider built from a declared one, when the input driver
discovers it (with `MarimoWidgetDriver`: slider, number, checkbox, switch,
radio, or dropdown). Another control that a state rebuilds, such as
`mo.ui.text` or `mo.ui.multiselect`, keeps its constructor value in Python
while its frontend shows the earlier value. Restoration runs on success,
failure, and cancellation, including a state whose run failed.

Cancellation from asyncio, such as `asyncio.timeout()`, `asyncio.wait_for()`,
or `Task.cancel()`, waits for the same restoration. On asyncio, `record()`,
`plan.record()`, and `record_notebook()` run the export in a task of their own
and cancel it through AnyIO. The call returns after restoration and, for
`record_notebook()`, after the owned host stopped. It then raises the caller's
`CancelledError` or `TimeoutError`, or the error the export ended with.

The recorder writes the baseline value to a control whose Python value
differs from it. A write sets the frontend too, so a control that started
with a stale frontend value then shows its baseline value. A control that a
failed state left undefined returns when restoration reruns its defining
cell.

Restoration reports a conflict when its revision check detects another
client's edit. When the bound `InputDriver` reports `atomic_cas = True`, the
host checks the expected revision and applies the write in one atomic step,
so a concurrent author edit is rejected with `conflict` without overwriting
it. When `atomic_cas = False` (as with `MarimoWidgetDriver` on a plain
marimo host), the revision check and the widget write are separate host
requests, so a write by another client between those requests can be
overwritten; use an owned notebook copy when export needs exclusive control.

Rerunning a restored defining cell recreates the controls built from its
variables. A control that another client had changed loses that value to
the rerun, and restoration reports a conflict for it. A control whose
defining cell another client changed stays as that cell left it. The
recorder leaves a control alone when it could not confirm its last write to
it. A conflict, an unconfirmed write, or a failed host request fails
restoration after the remaining inputs are restored. After one failed
request, restoration still restores every input except the inputs whose
write that request left unconfirmed. After two failed requests in a row it
stops. The raised error names each input that restoration left away from
the baseline and the reason: another client changed it or its defining
cell, its write is unconfirmed, it is undefined, or the host failed. A
retried cell edit or run reuses its request key, so the host answers with
the request that already landed instead of applying it again. A failed
restoration stops publication. When capture already failed, `record()`
raises the capture error and its notes carry the restoration error.

The recorder treats a control recreated between its own run or write and
its next read of the variable records as recreated by that run or write.
If a host request fails in that interval, the interval lasts until
restoration reads them. Restoration can return a control that another
client recreated during the interval to the baseline without reporting a
conflict. A control that another client wrote after it was recreated has a
new revision, and restoration reports it as a conflict. The recorder reads
the value of a control once for each revision, so a view defined in the same
cell as its parent, whose value changes without a new revision, keeps the
value the recorder last read.

Keep the default `restore=True` on a host that stays in use after
recording, such as a host found with discovery or one an application
keeps serving. Pass `restore=False` when the host closes after recording
and its notebook copy is discarded, as with the `open_host()` block above.
With `restore=False`, the recorder discovers controls by their state-space
names and leaves the inputs at the last recorded state. `record_notebook()`
and `marimo-export record` record their private copy this way.

## Reads, snapshots, and files

`ReadSpec(variable, pointer="", transform=None, accept=(), size=None)`
selects a variable, an optional
[JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901), an optional
[`Transform`](python/values#transform), ordered media types, and an optional
`Size`. A concrete media type asks for data, and an empty `accept` or `*/*`
requests the notebook's own display. `record(..., rules=...)` applies a
sequence of [`Rules`](python/values#rules) to every read and lists their
`language` and `sha256` in `recording.provenance.rules`. Each read keeps the
accepted representation, the `accepted` entry that produced it, its
transform's `language` and `sha256`, and its variable revision. Before any
input changes, `record()` passes every read and the session rules to the
bound `ValueReader`'s [`check`](python/host-client#capability-adapters-and-drivers),
and a refusal, such as `HostError("unsupported-operation")` for a transform
language the reader cannot run, ends the recording with the inputs unchanged.

By default, a missing variable or a failed read stops publication.
With `record_read_problems=True`, each state can keep successful reads
alongside the read problems that describe the value in that state: status
404 for a missing pointer target, 406 for a value with no representation in
the accepted types, and 413 for a value whose every acceptable
representation exceeds the member budget. A recorded problem keeps the
host's own problem `type`, `title`, and `status`, with the live `path` and
`fix` folded into its `detail`. Inspect them through
`state.read_problem_names` and `state.read_problem(name)` (calling
`state.read(name)` raises `RecordingError(code="read_problem", problem=...)`).
A variable with no binding in that state has no entry in either map. Every
other failure stops publication and keeps the prior recording: invalid
source (400), forbidden reads (403), nondeterministic reads (409), a raising
transform or caller rule, an unsupported operation (501), and budget,
transport, media retrieval, and snapshot consistency failures. The
[recording specification](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md#read-problems)
owns this table.

The state includes the settled authored cell executions with their retained
outputs and console. A cell that stopped or failed retains the outcome the
host reported. A cache restore can omit console text. Cell source is withheld
by default. Pass `include_code=True` to retain source that the host exposes.
Rendered output and variable values can themselves reveal source or other
notebook data.

`widgets=None` records the widget snapshot when a usable `InputDriver` binds
and the notebook has an active runtime. `widgets=True` requires an input
driver. Inputs bound to controls always need control reads to verify the
captured state. The recorder checks required drivers before applying inputs
and checks for changed data during capture. Keep the host connected through
the complete operation.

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
`result.state("monthly").extension("org.example.report").media("label").bytes`
returns `b"30 days"`. An application can await its own render service inside
the callback. A callback failure fails publication. The `extensions=`
argument supplies manifest-level extension records.
