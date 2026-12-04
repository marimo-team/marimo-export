---
title: "Recorder"
description: "Drive a connected host client through selected states, discover control domains, restore inputs, and attach extensions."
---

# Recorder

Programmatic recording over a connected [`HostClient`](python/host-client),
including finite control discovery, input restoration, read problems, and
per-state extensions.

```python
import asyncio

from marimo_export import ReadSpec, StateSpace
from marimo_export.host import open_host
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
            restore=False,
        )

    print(result.state("monthly").read("days").json())
    # 30


asyncio.run(main())
```

## `record()`

```python
async def record(
    host: HostClient,
    notebook_id: str,
    destination: str | os.PathLike[str],
    *,
    states: StateSpace | None = None,
    reads: Mapping[str, ReadSpec] | None = None,
    rules: Sequence[Rules] = (),
    outputs: Collection[str] | Literal["all"] = "all",
    limits: RecordingLimits | None = None,
    ordinary: Collection[str] = (),
    widgets: bool | None = None,
    include_code: bool = False,
    record_read_problems: bool = False,
    extensions: Mapping[str, Extension] | None = None,
    extend_state: StateExtensions | None = None,
    replace: bool = False,
    restore: bool = True,
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
) -> Recording: ...
```

Captures every state in `states` into a staging directory, verifies the full
closure, restores inputs when `restore=True`, and publishes `destination`
atomically.

- `host`, `notebook_id`: connected `HostClient` and initialized notebook ID.
  Overlapping `record()` calls on the same `(host, notebook_id)` raise
  `HostError("conflict")`.
- `destination`: target directory (parent must exist, cannot contain any file
  returned by `host.notebook_files()`).
- `states` (default: `None`): `StateSpace` declaring rows and matrices. `None`
  records the baseline once as `default`.
- `reads` (default: `None`): mapping of read names to
  [`ReadSpec`](python/values#readspec).
- `rules` (default: `()`): session [`Rules`](python/values#rules) applied ahead
  of `DEFAULT_RULES` and recorded by digest in `recording.provenance.rules`.
- `outputs` (default: `"all"`): `"all"`, a collection of authored cell IDs, or
  `()` to keep structure and reads only.
- `limits` (default: `None`): `RecordingLimits` (`None` uses
  [reader defaults](recording#read-larger-recordings)).
- `ordinary` (default: `()`): variable names overridden by rewriting defining
  cells on an owned private copy.
- `widgets` (default: `None`): `None` captures widgets when an `InputDriver`
  binds and a runtime is active, `True` requires an `InputDriver`, `False` omits
  widget snapshots.
- `include_code` (default: `False`): retain visible cell source in recorded cell
  records.
- `record_read_problems` (default: `False`): save status 404, 406, and 413 read
  problems beside successful reads instead of failing publication.
- `extensions` (default: `None`): manifest-level mapping of dotted namespaces to
  `Extension` records.
- `extend_state` (default: `None`): async callback
  `(ExtensionContext) -> Awaitable[Mapping[str, Extension]]` called per state.
- `replace` (default: `False`): replace an existing complete recording at
  `destination` after verification.
- `restore` (default: `True`): return changed inputs to baseline after capture.
- `adapters` (default: `()`), `drivers` (default: `None`): overrides passed to
  [`resolve_drivers()`](python/host-client#capability-adapters-and-drivers).

**Returns**: verified `Recording` opened at `destination`. Emits
`RecordingPublicationWarning` if post-commit directory sync or retired-directory
cleanup fails after publication.

## `discover_states()`

```python
async def discover_states(
    host: HostClient,
    notebook_id: str,
    *,
    names: Iterable[str] | None = None,
    max_states: int = 10_000,
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
) -> StateSpace: ...
```

Builds a `StateSpace` matrix from finite control domains reported by the
resolved `InputDriver`, using the current baseline as `default_state`.

- `names` (default: `None`): control names to include (`None` includes every
  discovered control with a finite domain).
- `max_states` (default: `10000`): maximum Cartesian product size (`1` through
  `10000`). Exceeding it raises `HostError("too-many-states")`.
- `adapters` (default: `()`), `drivers` (default: `None`): overrides passed to
  `resolve_drivers()`.

**Errors**: `ValueError` for out-of-range `max_states`, or `HostError`
(`not-found`, `invalid-control`, `conflict`, `runtime-changed`,
`too-many-states`).

## Selecting inputs

`states=None` captures the current notebook once as `default`. Sparse rows
inherit missing inputs from the baseline, and rows resolving to the same
complete input vector share one state while keeping every alias. The recorder
captures the baseline-matching state first before writing any input, then
captures remaining states in state-space order (`recording.json` lists states in
state-space order).

Controls use frontend values (such as a list of selected labels for a dropdown).
A control's baseline is the value its Python object holds in frontend format.
For a control no client has written yet, `MarimoWidgetDriver` reads its
attribute via the resolved `ValueReader` (`value` for slider, number, checkbox,
and switch, and `selected_key` for dropdown). When that read is unavailable or
for a radio button, the driver uses the constructor value if it matches the
frontend. If the frontend shows another value, a declared control raises
`HostError` naming it (write the control once or grant the read), while an
undeclared control is skipped for restoration and `discover_states()`.

For ordinary inputs, pass `ordinary=("threshold",)` and include them in
`states`. The resolved `SourceOverrideDriver` (`PythonAstOverrideDriver` on
marimo hosts) rewrites defining cells on an owned private copy
(`host.owns(notebook_id)` is `True`), guarding each edit with cell etags and
rerunning affected cells.

## Restoring inputs

With `restore=True` (the default), `record()` restores changed inputs to the
baseline on success, failure, and cancellation (including `asyncio.timeout()`,
`asyncio.wait_for()`, and `Task.cancel()`, which wait for restoration before
raising):

1. Restores and reruns defining cells of ordinary inputs.
2. Restores controls that `record()` wrote.
3. Restores discovered controls recreated by those runs and writes (on
   `MarimoWidgetDriver`: slider, number, checkbox, switch, radio, and dropdown).
   Controls outside that set (such as `mo.ui.text` or `mo.ui.multiselect`) keep
   their constructor value when recreated.

When `InputDriver.atomic_cas` is `True`, the host checks the expected revision
and writes atomically, rejecting concurrent edits with `conflict`. When
`atomic_cas` is `False` (as with `MarimoWidgetDriver` on plain marimo), revision
check and write are separate requests, so a concurrent write between them can be
overwritten. Use an owned private copy for exclusive control.

Restoration skips controls whose defining cell another client edited or whose
last recorder write was unconfirmed, reports conflicts and failed requests after
restoring remaining inputs (stopping after two consecutive host failures), and
reuses request keys on retries. Failed restoration blocks publication. When
capture already failed, `record()` raises the capture error with the restoration
failure attached as an exception note.

Keep `restore=True` on any borrowed host that stays open. Pass `restore=False`
only when closing a private copy right after capture (as `record_notebook()` and
`marimo-export record` do).

## Reads, snapshots, and files

Before changing any input, `record()` validates all reads and session `rules`
via the bound `ValueReader`'s
[`check()`](python/host-client#capability-adapters-and-drivers). Any refusal
(`unsupported-operation` or `invalid-request`) stops immediately with all inputs
untouched. See [Values, transforms, and rules](python/values).

Each state stores settled executions with selected cell outputs and console
items, plus referenced files from the bound `ResourceReader` (hosts without one
record outputs and reads with no files). Stopped or failed cells keep their
host-reported outcome. Cached cells may omit console output.

By default, any missing variable or failed read aborts publication. With
`record_read_problems=True`, three value-specific host errors are stored beside
successful reads: status `404` (missing pointer target), `406` (no acceptable
representation), and `413` (exceeds member budget). Inspect them via
`state.read_problem_names` and `state.read_problem(name)`. Calling
`state.read(name)` raises `RecordingError(code="read_problem", problem=...)`.
Unbound variables appear in neither map. All other failures (400, 403, 409, 500,
501, transport, or snapshot mismatch) abort publication and leave any prior
recording untouched. See
[Read problems](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md#read-problems).

## Application extensions

Pass `extensions=` for manifest-level extensions and `extend_state=` for
per-state async extensions. `extend_state` receives an `ExtensionContext`:

- `context.inputs`: complete portable JSON input vector for the state.
- `context.state`: captured state record (snapshot, reads, files).
- `context.media(data: bytes, mimetype: str, *, width: int | None = None, height: int | None = None) -> Media`:
  writes hash-addressed bytes into staging and returns its `Media` reference.

```python
from marimo_export.recording import Extension


async def report_label(context):
    days = context.inputs["days"]
    label = context.media(f"{days} days".encode("utf-8"), "text/plain")
    return {
        "org.example.report": Extension(data={"version": 1}, media={"label": label}),
    }
```

Passing `extend_state=report_label` makes
`result.state("monthly").extension("org.example.report").media("label").bytes`
return `b"30 days"`. Callbacks may await external render services. Any exception
from `extend_state` aborts publication.
