---
title: "Python API"
description: "Contracts for top-level marimo_export exports: record_notebook, RecordingPlan, read, ExportOperation, open_recording, Recording, State, and MediaValue."
---

# Python API

Record a notebook file, read one live value, follow progress through an `ExportOperation`, or open and verify a recording in Python.

```python
import asyncio

from marimo_export import RecordingPlan, record_notebook

plan = RecordingPlan.from_file("report.plan.yaml")
report = asyncio.run(record_notebook("report.py", "dist/report", plan=plan))
print(report.state("monthly").read("summary").json())
# {'days': 30, 'label': 'Last 30 days'}
```

In an async application, await `record_notebook(...)` directly.

## `record_notebook()`

```python
async def record_notebook(
    notebook: str | os.PathLike[str],
    destination: str | os.PathLike[str],
    *,
    plan: RecordingPlan | None = None,
    replace: bool = False,
    adapters: Iterable[HostAdapter] = (),
    drivers: HostDrivers | None = None,
    **launch: Unpack[LaunchOptions],
) -> Recording: ...
```

Launches an owned host over a private copy of `notebook`, starts its runtime, runs all cells, records `plan`, verifies and publishes `destination`, and closes the host. Because closing discards the private copy, inputs are left at the last state (`restore=False`).

- `notebook`: Path to a notebook file (directories raise `ValueError`).
- `destination`: Output directory whose parent must exist.
- `plan` (default: `None`): `RecordingPlan` to apply. `None` records the current state once as `default`.
- `replace` (default: `False`): Replace an existing recording at `destination` after verification succeeds.
- `adapters` (default: `()`), `drivers` (default: `None`): Adapter and driver overrides for the launched host.
- `**launch`: [`LaunchOptions`](python/host-client#launchers-and-launch-options) (`launcher`, `environment`, `share_cache`, `copy_limit`, `exclude`, `startup_timeout`, `timeout`). `timeout` defaults to `60.0` seconds. `launcher` defaults to `MarimoLauncher()`.

**Returns**: Verified `Recording` opened at `destination`.

**Errors**: Raises `TypeError` or `ValueError` for invalid arguments, `DeliveryError` for destination conflicts, `HostError` for host or run failures, and `RecordingError` if verification fails.

## `RecordingPlan`

```python
@dataclass(frozen=True, slots=True, kw_only=True)
class RecordingPlan:
    states: StateSpace | None = None
    reads: Mapping[str, ReadSpec] = {}
    rules: tuple[Rules, ...] = ()
    outputs: Literal["all"] | tuple[str, ...] = "all"
    ordinary: tuple[str, ...] = ()
    widgets: bool | None = None
    include_code: bool = False
    limits: RecordingLimits = RecordingLimits()
```

Immutable declaration of states, named reads, session rules, cell output selection, ordinary inputs, widget snapshots, code retention, and byte budgets.

- `RecordingPlan.from_file(path: str | os.PathLike[str]) -> RecordingPlan`: Loads a strict JSON or YAML [recording plan](recording-plan), resolving relative `rules` and file-backed `transform` paths against `path`'s parent directory. Raises `SpecError` on invalid syntax or fields.
- `await plan.record(host, notebook_id, destination, *, replace=False, restore=True, adapters=(), drivers=None) -> Recording`: Records an already initialized notebook on `host`. Keep `restore=True` on borrowed hosts and pass `restore=False` only when closing a private copy immediately after. See [Restoring inputs](recorder#restoring-inputs).

For per-state extension callbacks or control discovery, use [`marimo_export.recorder`](recorder). For direct host operations, use [`marimo_export.host`](python/host-client).

## Read a live value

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

Reads one variable from the notebook's current state, returning the same `ReadInfo` and `MediaValue` types produced by a recording.

- `host`, `notebook_id`: Connected `HostClient` and target notebook ID.
- `spec`: [`ReadSpec`](python/values#readspec)`(variable, pointer="", transform=None, accept=(), size=None)`.
- `rules` (default: `()`): Sequence of [`Rules`](python/values#rules) applied ahead of `DEFAULT_RULES`.
- `drivers` (default: `None`): Optional `HostDrivers` override.
- `max_bytes` (default: `67108864`, 64 MiB): Maximum byte size of the returned media.

**Returns**: `(ReadInfo, MediaValue)`. `info.accepted` is the matched entry of `accept` (a concrete media type or `*/*`), and `info.transform` is `SourceInfo(language, sha256)` or `None`.

**Errors**: Raises `TypeError` for non-`ReadSpec` or invalid `rules`, or `HostError` with one of these codes:

| `HostError.code`        | Cause                                                                                                                                                  |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `not-found`             | The notebook has no variable with `spec.variable`, or the JSON Pointer target is missing                                                               |
| `unsupported-operation` | Bound value reader's [`check()`](python/host-client#capability-adapters-and-drivers) refuses the read (for example an unsupported language or feature) |
| `invalid-request`       | A transform or `Rules` file fails to compile or load (HTTP 400)                                                                                        |
| `not-acceptable`        | No accepted media type represents the value (HTTP 406). `error.problem` includes `path`, `value_type`, `accept`, `available`, and `fix`                |
| `read-failed`           | A transform, supplied rule, or pointer lookup raised an exception (HTTP 500)                                                                           |
| `nondeterministic`      | Two runs over the same revision produced different bytes (HTTP 409)                                                                                    |
| `timeout`               | The read exceeded `host.timeout`                                                                                                                       |

```python
from marimo_export import ReadSpec, Rules, Transform, read

spec = ReadSpec(
    "orders",
    transform=Transform("lambda orders: orders[-5:]"),
    accept=("application/json",),
)
info, media = await read(host, notebook_id, spec, rules=[Rules.from_file("rules.py")])
print(info.revision, media.json())
```

## `ExportOperation`

```python
from marimo_export.operation import ExportOperation, ExportSnapshot, HostIds, ReadFailure
```

Tracks one `record_notebook()`, `plan.record()`, or `record()` call through immutable sequenced `ExportSnapshot` records.

- `operation.snapshot -> ExportSnapshot`: Current complete snapshot (`export_id`, `sequence`, `kind`, `phase`, `outcome`, `publication`, `restoration`, `completed`, `total`, `code`, `state`, `host: HostIds`, `read_failures: tuple[ReadFailure, ...]`, `read_failure_count`, `cancel_requested`, `.terminal`, `.wire()`).
- `await operation.run(work: Callable[[], Awaitable[T]]) -> T`: Awaits `work()` once. Raises `RuntimeError` if called twice or if a second export starts inside `work`. Raises `marimo_export.errors.ExportCancelled` when cancelled by `cancel()`.
- `operation.cancel() -> None`: Requests cancellation on the event-loop thread. Restoration and cleanup still complete before `run()` raises `ExportCancelled`.
- `async with operation.subscribe(*, limit: int = 64) as updates`: Yields an `AsyncIterator[ExportSnapshot]`. Buffers up to `limit` snapshots (a gap in `sequence` indicates skipped intermediate updates). Subscribing after completion yields only the terminal snapshot.

Check `operation.snapshot.publication` (`committed` or `committed_with_warnings`) after cancellation or failure to know whether the destination already holds the new recording. `snapshot.wire()` returns the version 1 JSON object validated by the [operation v1 schema](https://github.com/marimo-team/marimo-export/blob/main/protocols/operation/operation.v1.json).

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
# succeeded weekly
```

## `open_recording()`

```python
def open_recording(
    path: str | os.PathLike[str],
    *,
    limits: RecordingLimits | None = None,
) -> Recording: ...
```

Reads and validates `path/recording.json` and returns a `Recording` handle whose states and media load and verify on demand.

- `path`: Directory containing `recording.json`.
- `limits` (default: `RecordingLimits(manifest_bytes=16777216, member_bytes=67108864, total_bytes=536870912)`): Byte budgets for the manifest, each member file, and full verification closure.

```python
from marimo_export import open_recording

report = open_recording("dist/report")
report.verify()
monthly = report.state({"days": 30})
summary = monthly.read("summary", accept=["application/json"])
print(summary.json())
# {'days': 30, 'label': 'Last 30 days'}
```

### `Recording`

| Member                            | Contract                                                                                                                            |
| --------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| `recording.path`                  | Resolved `Path` of the recording directory                                                                                          |
| `recording.default_state`         | Default state alias (`str`)                                                                                                         |
| `recording.inputs`                | Mapping of input names to `"control"` or `"ordinary"`                                                                               |
| `recording.states`                | `tuple[StateDescriptor, ...]` (`names`, `inputs`) in manifest order                                                                 |
| `recording.provenance`            | `Provenance(notebook_id, source, document_etag, rules)` where `rules` is `tuple[SourceInfo, ...]` in session order                  |
| `recording.outputs`               | `"all"` or `tuple[str, ...]` of selected cell IDs                                                                                   |
| `recording.catalog`               | `tuple[Event, ...]` of recorded host catalog events                                                                                 |
| `recording.state(selection=None)` | Opens and verifies the default state (`None`), an alias (`str`), or a complete input vector (`Mapping`), returning `State`          |
| `recording.extension(namespace)`  | Returns `ExtensionHandle` for a manifest-level dotted namespace, or `None`                                                          |
| `recording.extensions()`          | `tuple[str, ...]` of manifest-level extension namespaces                                                                            |
| `recording.verify()`              | Checks every referenced state document and media file (including extension media) against length, SHA-256, and `limits.total_bytes` |

### `State`, `MediaValue`, and `ExtensionHandle`

| Member                                                                       | Contract                                                                                                                                                                                                                                           |
| ---------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `state.names`, `state.inputs`                                                | `tuple[str, ...]` of aliases and frozen complete input vector                                                                                                                                                                                      |
| `state.read_names`                                                           | `tuple[str, ...]` of successful named reads                                                                                                                                                                                                        |
| `state.read_problem_names`                                                   | `tuple[str, ...]` of named reads that recorded a host problem                                                                                                                                                                                      |
| `state.file_paths`                                                           | `tuple[str, ...]` of recorded logical notebook file paths                                                                                                                                                                                          |
| `state.read(name, accept=None)`                                              | Returns verified `MediaValue`. When `accept` is passed, replays by media preference using [`negotiate()`](python/values#negotiate) and raises `RecordingError(code="not_acceptable")` with `.available` and a 406 `.problem` when no entry matches |
| `state.read_meta(name)`                                                      | Returns `ReadInfo(variable, variable_id, pointer, transform, accept, accepted, revision, media)` or `None`                                                                                                                                         |
| `state.read_problem(name)`                                                   | Returns `ReadProblemInfo(variable, variable_id, pointer, transform, accept, revision, problem)` or `None`                                                                                                                                          |
| `state.file(path)`                                                           | Returns verified `MediaValue` for a recorded notebook file, or raises `RecordingError(code="not_found")`                                                                                                                                           |
| `state.file_meta(path)`                                                      | Returns `MediaInfo(mimetype, size, width, height)` or `None`                                                                                                                                                                                       |
| `state.extension(namespace)`                                                 | Returns `ExtensionHandle` for a state-level dotted namespace, or `None`                                                                                                                                                                            |
| `state.extensions()`                                                         | `tuple[str, ...]` of state-level extension namespaces                                                                                                                                                                                              |
| `state.snapshot()`                                                           | Returns `NotebookSnapshot(events, controls, widgets)`                                                                                                                                                                                              |
| `media.bytes`, `media.mimetype`, `media.size`, `media.width`, `media.height` | Verified `bytes`, concrete media type, byte length, and optional CSS pixel dimensions                                                                                                                                                              |
| `media.text()`, `media.json()`                                               | Decodes verified bytes as UTF-8 text or [portable JSON](portable-json). Use `media.text()` with a lossless JSON parser when consuming exact 64-bit integer IDs                                                                                     |
| `extension.namespace`, `extension.data`, `extension.media_names`             | Extension dotted namespace, frozen portable JSON payload, and media key tuple                                                                                                                                                                      |
| `extension.media(name)`, `extension.media_meta(name)`                        | Reads verified `MediaValue` or `MediaInfo \| None` for a named extension media entry                                                                                                                                                               |

Top-level `marimo_export` also re-exports [`negotiate()`](python/values#negotiate) and [`is_text()`](python/values#is-text) for replay matching and text media checks.

### `RecordingError` codes

| `RecordingError.code` | Cause                                                                                                                                                                     |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `not_found`           | Recording directory, `recording.json`, state alias, input vector, read name, file path, or extension media key is absent                                                  |
| `integrity`           | Referenced state document or media file is missing, disagrees with its declared size or SHA-256 digest, or has conflicting control values                                 |
| `limit_exceeded`      | Manifest, member file, or verification closure exceeds `RecordingLimits`                                                                                                  |
| `invalid_format`      | Document or decoded media violates Recording v1 schema, UTF-8, or portable JSON rules                                                                                     |
| `read_problem`        | `state.read(name)` matched a recorded read problem (in `.problem`, status 404, 406, or 413). `.available` is `()`                                                         |
| `not_acceptable`      | `state.read(name, accept=...)` matched no entry. `.available` holds `(accepted,)` for a successful read or `()` for a read problem, and `.problem` is a 406 `ReadProblem` |
