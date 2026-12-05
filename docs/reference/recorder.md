---
title: "Recorder"
description: "Drive a connected host client through selected states, discover control domains, restore inputs, and attach extensions."
---

# Recorder

Drive an initialized [HostClient](python/host-client) through a state space, discover finite control domains, record read problems, and attach per-state extensions.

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

Captures every state in `states` into a staging directory, verifies the complete recording closure, restores notebook inputs when `restore=True`, and publishes `destination` atomically.

- `host`, `notebook_id`: Connected `HostClient` and initialized notebook ID. Overlapping `record()` calls on the same `(host, notebook_id)` raise `HostError("conflict")`.
- `destination`: Target directory whose parent must exist. Cannot contain any file returned by `host.notebook_files()`.
- `states` (default: `None`): `StateSpace` declaring named rows and matrices. `None` records the baseline once as `default`.
- `reads` (default: `None`): Mapping of read names to [`ReadSpec`](python/values#readspec).
- `rules` (default: `()`): Session [`Rules`](python/values#rules) applied ahead of `DEFAULT_RULES` to every read and recorded by digest in `recording.provenance.rules`.
- `outputs` (default: `"all"`): `"all"` to capture all authored cells' output and console, a collection of cell IDs to capture only those cells, or `()` to keep structure and reads only.
- `limits` (default: `None`): `RecordingLimits` bounding manifest, member, and total verification sizes. `None` uses [reader defaults](recording#read-larger-recordings).
- `ordinary` (default: `()`): Variable names overridden by rewriting their defining cells on an owned private copy.
- `widgets` (default: `None`): `None` captures a widget snapshot when an `InputDriver` binds and a runtime is active. `True` requires an `InputDriver`. `False` omits widget snapshots.
- `include_code` (default: `False`): Retain visible cell source in recorded cell records.
- `record_read_problems` (default: `False`): Store status 404, 406, and 413 read problems beside successful reads instead of failing publication.
- `extensions` (default: `None`): Manifest-level mapping of dotted namespaces to `Extension` records.
- `extend_state` (default: `None`): Async callback `(ExtensionContext) -> Awaitable[Mapping[str, Extension]]` invoked for each state.
- `replace` (default: `False`): Replace an existing complete recording at `destination` after verification.
- `restore` (default: `True`): Return changed inputs to the baseline after capture.
- `adapters` (default: `()`), `drivers` (default: `None`): Overrides passed to [`resolve_drivers()`](python/host-client#capability-adapters-and-drivers).

**Returns**: Verified `Recording` opened at `destination`. Emits `RecordingPublicationWarning` if post-commit directory sync or retired-directory cleanup fails after `destination` is published.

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

Builds a `StateSpace` matrix from the finite control domains exposed by the notebook's resolved `InputDriver`, using the current baseline as `default_state`.

- `names` (default: `None`): Control variable names to include. `None` includes every discovered control with a finite domain.
- `max_states` (default: `10000`): Maximum Cartesian product size (`1` through `10000`). Exceeding it raises `HostError("too-many-states")`.
- `adapters` (default: `()`), `drivers` (default: `None`): Overrides passed to `resolve_drivers()`.

**Errors**: Raises `ValueError` for out-of-range `max_states`, or `HostError` (`not-found`, `invalid-control`, `conflict`, `runtime-changed`, `too-many-states`).

## Selecting inputs

`states=None` captures the current notebook once as `default`. In a `StateSpace`, sparse state rows inherit missing inputs from the captured baseline, and rows that resolve to the same complete input vector share one state while keeping every alias. The recorder captures the state matching the baseline first, before changing any input, then captures remaining states in state-space order. `recording.json` lists states in state-space order.

Controls use frontend values (such as a list of selected strings for a dropdown). A control's baseline is the value its Python object holds in frontend format. For a control no client has written since creation, `MarimoWidgetDriver` reads its attribute through the resolved `ValueReader` (`value` for slider, number, checkbox, switch, and `selected_key` for dropdown). When that read is unavailable or for a radio button, the driver uses the constructor value if the frontend displays it. If the frontend displays another value, a declared control raises `HostError` naming it (set the control once or grant the read), while an undeclared control is omitted from restoration and `discover_states()`.

For ordinary inputs, pass `ordinary=("threshold",)` and include them in `states`. The recorder plans and rewrites defining cells through the resolved `SourceOverrideDriver` (`PythonAstOverrideDriver` on marimo hosts) on an owned private copy (`host.owns(notebook_id)` is `True`), guarding each edit with cell etags and rerunning affected cells.

## Restoring inputs

With `restore=True` (the default), `record()` returns changed inputs to the captured baseline on success, failure, and cancellation (including `asyncio.timeout()`, `asyncio.wait_for()`, and `Task.cancel()`, which wait for restoration before raising). Restoration runs in order:

1. Restores and reruns defining cells of ordinary inputs.
2. Restores controls that `record()` wrote.
3. Restores discovered controls recreated by those runs and writes (with `MarimoWidgetDriver`: slider, number, checkbox, switch, radio, and dropdown). Controls outside that set (such as `mo.ui.text` or `mo.ui.multiselect`) keep their constructor value in Python when recreated.

When the bound `InputDriver` reports `atomic_cas = True`, the host checks the expected revision and writes in one atomic step, rejecting concurrent edits with `conflict` without overwriting them. When `atomic_cas = False` (as with `MarimoWidgetDriver` on a plain marimo host), the revision check and write are separate host requests, so a concurrent write between them can be overwritten. Use an owned private copy when export needs exclusive control.

Restoration skips controls whose defining cell another client edited or whose last recorder write could not be confirmed, reports conflicts and failed requests after restoring remaining inputs (stopping after two consecutive host failures), and reuses request keys on retries. A failed restoration blocks publication. When capture already failed, `record()` raises the capture error with the restoration failure attached as an exception note.

Keep `restore=True` on any borrowed host that stays open. Pass `restore=False` only when closing a private copy immediately after capture, as `record_notebook()` and `marimo-export record` do.

## Reads, snapshots, and files

Before changing any input, `record()` validates every named read and session `rules` through the bound `ValueReader`'s [`check()`](python/host-client#capability-adapters-and-drivers). A refusal (such as `HostError("unsupported-operation")` or `HostError("invalid-request")`) stops the recording with all inputs untouched. See [Values, transforms, and rules](python/values) for `ReadSpec`, `Transform`, `Rules`, and `Size`.

Each captured state stores settled cell executions with selected cell outputs and console items, plus referenced files found by the bound `ResourceReader` (hosts without a `ResourceReader` record outputs and reads with no files). Cells that stopped or failed retain their host-reported outcome. Restored cached cells can omit console output.

By default, any missing variable or failed read aborts publication. With `record_read_problems=True`, each state stores three value-specific host errors beside successful reads: status `404` (missing pointer target), `406` (no acceptable representation), and `413` (exceeds member budget). Inspect them via `state.read_problem_names` and `state.read_problem(name)`. Calling `state.read(name)` raises `RecordingError(code="read_problem", problem=...)`. Unbound variables appear in neither map. All other failures (400, 403, 409, 500, 501, transport, or snapshot consistency errors) stop publication and keep any prior recording intact. See [Read problems](https://github.com/marimo-team/marimo-export/blob/main/protocols/recording/README.md#read-problems).

## Application extensions

Pass `extensions=` for manifest-level extensions and `extend_state=` to compute per-state extensions asynchronously. The callback receives an `ExtensionContext`:

- `context.inputs`: Complete portable JSON input vector for the state.
- `context.state`: Captured state record (notebook snapshot, reads, files).
- `context.media(data: bytes, mimetype: str, *, width: int | None = None, height: int | None = None) -> Media`: Writes content-addressed media bytes into the staging directory and returns its `Media` reference.

```python
from marimo_export.recording import Extension


async def report_label(context):
    days = context.inputs["days"]
    label = context.media(f"{days} days".encode("utf-8"), "text/plain")
    return {
        "org.example.report": Extension(data={"version": 1}, media={"label": label}),
    }
```

Passing `extend_state=report_label` makes `result.state("monthly").extension("org.example.report").media("label").bytes` return `b"30 days"`. Callbacks can await external render services. Any exception raised by `extend_state` aborts publication.
