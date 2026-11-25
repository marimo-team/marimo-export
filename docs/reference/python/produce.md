---
title: Produce an export from Python
description: Define an ExportSpec, inspect reusable work, prepare states, and write a verified notebook export.
---

# Produce an export from Python

`build()` prepares every distinct normalized state in an `ExportSpec` and writes
one verified notebook export. Equal authored rows share one state fingerprint
and execute once. Start with portable JSON when the consumer needs structured
records, arrays, or metrics:

```python
from pathlib import Path

from marimo_export import ExportSpec, OutputSpec, build

spec = ExportSpec(
    default_state="baseline",
    states={
        "baseline": {},
        "weekly": {"interval": "1wk"},
    },
    outputs={"summary": OutputSpec.json("report.summary")},
)

Path("dist").mkdir(exist_ok=True)
result = build("report.py", spec=spec, output="dist/report")
print(result.path)
```

`build()` runs the notebook with its current environment, file, credential, and
network access. It creates a temporary sibling copy beside the notebook, so the
notebook directory must be writable. The output directory's parent must already
exist. The authored notebook remains unchanged.

## `StateSpace`

```python
StateSpace(
    *,
    default_state: str,
    states: Mapping[str, Mapping[str, JsonValue]] | None = None,
    matrix: Mapping[str, list[JsonValue]] | None = None,
)
```

A `StateSpace` declares state rows independently of outputs. `states` maps
stable names to sparse input assignments. `matrix` expands the Cartesian
product of nonempty input domains into deterministic `matrix-000000` names.

```python
from marimo_export import ExportSpec, OutputSpec, StateSpace

state_space = StateSpace.from_file("states.yaml")
spec = ExportSpec.from_state_space(
    state_space,
    outputs={"summary": OutputSpec.json("report.summary")},
)
```

Methods and properties:

```python
StateSpace.from_file(path: str | os.PathLike[str]) -> StateSpace
StateSpace.from_yaml(text: str | bytes, *, source: str = "<memory>") -> StateSpace
StateSpace.from_value(value: object) -> StateSpace
StateSpace.json_schema() -> dict[str, object]
state_space.to_value() -> dict[str, object]
state_space.digest: str
ExportSpec.from_state_space(
    state_space: StateSpace,
    *,
    outputs: Mapping[str, OutputSpec],
) -> ExportSpec
```

`to_value()` returns normalized explicit states after matrix expansion. The
`digest` is the SHA-256 identity of that normalized form.

`from_file()` accepts `.json`, `.yaml`, and `.yml` files up to 16 MiB. JSON and
YAML reject duplicate keys. YAML also rejects aliases and merge keys. Both
formats enforce 256 container levels and 100,000 composed values. Invalid
documents and state-space values fail before planning with `SpecError` or
`TypeError` according to the rejected field.

## `ExportSpec`

```python
ExportSpec(
    *,
    default_state: str,
    states: Mapping[str, Mapping[str, JsonValue]],
    outputs: Mapping[str, OutputSpec],
)
```

An `ExportSpec` declares the finite state-output relation that consumers can
select:

- `default_state` names one entry in `states`.
- `states` maps authored aliases to sparse input assignments.
- `outputs` maps published names to `OutputSpec` values.

Planning infers the complete input-name set, fills omitted values from one
captured baseline, and deduplicates rows that resolve to the same complete input
vector. The immutable `states` and `outputs` mappings are sorted during
normalization.

Methods:

```python
ExportSpec.from_file(path: str | os.PathLike[str]) -> ExportSpec
ExportSpec.from_value(value: object) -> ExportSpec
ExportSpec.json_schema() -> dict[str, object]
spec.to_value() -> dict[str, object]
```

`from_file()` reads a UTF-8 `.json`, `.yaml`, or `.yml` file up to 16 MiB. It
rejects duplicate keys. YAML aliases and merge keys are invalid. `from_value()`
accepts an existing `ExportSpec` or validates the exact wire object.
`json_schema()` returns the Draft 2020-12 authoring schema. `to_value()` returns
detached mutable data.

Invalid wire values raise `SpecError`. Its code identifies the affected part as
`spec_invalid`, `spec_value_invalid`, `spec_output_invalid`, or
`spec_exporter_invalid`.

The [StateSpace and ExportSpec reference](../export-spec) defines state
values, matrix expansion, selector syntax, and the YAML and JSON shapes.

## `OutputSpec`

Use the factory that matches the stored representation:

```python
OutputSpec.json(selector: str, *, optional: bool = False) -> OutputSpec
OutputSpec.native(selector: str, *, optional: bool = False) -> OutputSpec
OutputSpec.export(
    selector: str, exporter: ExporterSpec, *, optional: bool = False
) -> OutputSpec
OutputSpec.output(
    selector: str, *, read_only: bool = False, optional: bool = False
) -> OutputSpec
OutputSpec.cell(
    name: str | None = None,
    *,
    id: str | None = None,
    read_only: bool = False,
    optional: bool = False,
) -> OutputSpec
```

| Factory    | Stored output                                                                                  |
| ---------- | ---------------------------------------------------------------------------------------------- |
| `json()`   | Canonical portable JSON of a notebook definition, with tables as rows and dates as ISO 8601    |
| `native()` | marimo cache representation for a scalar, JSON value, NumPy array, Arrow table, or `BlobAsset` |
| `export()` | `BlobAsset` or canonical JSON returned by an explicit exporter                                 |
| `output()` | Formatted `marimo.output.v1` snapshot and replay resources                                     |
| `cell()`   | Complete `marimo.cell.v1` snapshot selected by authored cell name or inspected runtime ID      |

`read_only=True` exports marimo tables and displayed dataframes with their
first page and lists the Python functions the table cannot call. See
[Read-only tables](../export-spec#read-only-tables).

`cell()` requires exactly one of `name` or `id`. Selected-value factories parse
the selector during construction with
[`ValueSelector`](values#valueselector). Invalid selectors and cell references raise
`SpecError` with a `spec_output_invalid` code.

`json()` stores the [JSON form](values#json-data) of the selected value, so a
pandas, Polars, or PyArrow table exports as a list of row objects and a date
exports as ISO 8601 text. A selector that steps from `None`, such as
`peak.label` while `peak` is `None`, exports `null`.

`optional=True` lets the output be unavailable in a state where its selector
names a missing attribute or item, its exporter raises a plain
`RepresentationError`, or a cell in its dependency closure calls `mo.stop`. The
`RepresentationRenderError`, `RepresentationDependencyError`, and
`RepresentationTooLarge` subclasses still fail the build. The export records the reason
in that state, and readers expose it as
[`ExportOutput.unavailable`](reader#exportoutput). A required output fails with
`output_execution_failed` under the same conditions. `OutputSpec.optional`
holds the flag.

`OutputSpec.source` exposes the normalized source record for inspection. Its
concrete source-record classes are not public construction helpers. Construct an
output through the five factories and use `ExportSpec.to_value()` when code
needs the portable source shape.

## Built-in exporters

Typed factories return immutable `ExporterSpec` values. Install
`marimo-export[producer]` in the notebook environment, then add the libraries
needed by the selected inputs and formats.

```python
from marimo_export.exporters import altair, anywidget, blob, media, parquet
```

| Factory                                                                              | Defaults                                             | Format library                                                                                       |
| ------------------------------------------------------------------------------------ | ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `media(accept, *, scale=1.0, size=None)`                                             | Media types in preference order, positive scale      | Depends on the value and requested media type                                                        |
| `altair.vegalite()`                                                                  | No options                                           | [Altair](https://altair-viz.github.io/) for chart objects. A Vega-Lite mapping is accepted directly. |
| `altair.png(*, scale=1.0)`                                                           | Positive finite scale                                | [vl-convert-python](https://pypi.org/project/vl-convert-python/) renders the PNG                     |
| `anywidget.bundle()`                                                                 | No options                                           | [anywidget](https://anywidget.dev/) supplies the notebook widget                                     |
| `parquet.table(*, compression="snappy", filename=None)`                              | `snappy`, `none`, `gzip`, `brotli`, `lz4`, or `zstd` | [PyArrow](https://arrow.apache.org/docs/python/parquet.html) writes the table                        |
| `blob.json(*, media_type="application/json", filename=None, metadata=None)`          | Canonical JSON bytes                                 | Included with the producer                                                                           |
| `blob.text(*, media_type="text/plain; charset=utf-8", filename=None, metadata=None)` | UTF-8 text                                           | Included with the producer                                                                           |
| `blob.html(*, filename=None, metadata=None)`                                         | UTF-8 HTML                                           | Included with the producer                                                                           |

`media()` renders the selected value in the first media type of `accept` that
it supports, with the rules of
[`represent()`](values#represent). It draws matplotlib figures with the
notebook's matplotlib and calls display methods on other values. It uses
`vl-convert-python` for PDF, SVG, and PNG renderings of Vega-Lite charts. A PNG
rendered from a figure or chart records its display size as `width` and `height`
in the `BlobAsset` metadata. A [`Size`](values#size) draws a matplotlib figure or a
single or layered Vega-Lite chart at that size in points, such as the column
width a document measured or the height at which it places an image. One output
keeps one media type across states, so give each state a value of the same kind.
For a required output, a state whose value supports none of the accepted types,
or whose selector names an unavailable step, stops the build with `OutputError`
(`output_execution_failed`). Its message gives the reason, and its details name
the state, output, and selector. An
[optional output](../export-spec#optional-outputs) records that state as
unavailable.

`altair.png()` renders an Altair chart as a PNG, the same image that
`media(["image/png"], scale=scale)` renders for a chart. Its `BlobAsset`
metadata records `scale` beside `width` and `height`.

```python
from marimo_export.values import Size

figure = OutputSpec.export("figure", media(["application/pdf", "image/svg+xml"]))
column_figure = OutputSpec.export("figure", media(["application/pdf"], size=Size(251.3)))
```

`marimo_export.exporters.parquet.Compression` is the type alias for the six
accepted Parquet compression strings.

`filename` must become a portable basename when the exporter returns its
`BlobAsset`. `metadata` must be a portable JSON object.

### `ExporterSpec` and `importable()`

```python
from marimo_export.exporters import ExporterSpec, importable

exporter = importable(
    "market_summary:encode",
    options={"currency": "USD"},
    dependencies=("market_summary.formatting",),
)
```

```python
ExporterSpec(
    name: str,
    *,
    options: Mapping[str, JsonValue] | None = None,
    dependencies: tuple[str, ...] = (),
)
ExporterSpec.from_value(value: object) -> ExporterSpec
exporter.to_value() -> JsonValue
importable(
    name: str,
    *,
    options: Mapping[str, JsonValue] | None = None,
    dependencies: tuple[str, ...] = (),
) -> ExporterSpec
```

A custom name uses `module:symbol`. Option keys must be non-keyword Python
identifiers. `dependencies` contains at most 256 sorted, unique importable module
names whose source affects the returned bytes. Custom exporter calls run for
every state that needs preparation. A live session keeps already imported
modules, so restart it after changing custom exporter source.

### `BlobAsset`

Custom exporters return `marimo_export.outputs.BlobAsset` or a JSON value:

```python
from marimo_export.outputs import BlobAsset


def encode(value: str, *, currency: str = "USD") -> BlobAsset:
    return BlobAsset(
        data=value.encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        filename="summary.txt",
        metadata={"schema": "example.summary.v1", "currency": currency},
    )
```

```python
BlobAsset(
    *,
    data: bytes,
    media_type: str | None = None,
    filename: str | None = None,
    metadata: Mapping[str, object] | None = None,
)
```

`data` must be `bytes`. `filename` must be a portable basename. `metadata` is
copied, normalized, and exposed as recursively immutable portable JSON. Its
canonical encoding is limited to 256 KiB. Supply `media_type` for a value that
will enter a notebook export. Export production rejects a `BlobAsset` whose
media type is absent or invalid.

An exporter that returns a JSON value produces the canonical `marimo.json.v1`
representation of `OutputSpec.json()`, and readers return it through
`output.json()`:

```python
def summarize(value) -> dict[str, object]:
    return {"rows": value.num_rows, "columns": value.column_names}
```

One output keeps one codec across states, so an exporter returns a `BlobAsset`
for every state or a JSON value for every state. Any other result raises
`OutputError` with code `output_execution_failed` and `exception_type`
`TypeError`.

## `plan()`

```python
plan(
    source: str | os.PathLike[str],
    *,
    spec: ExportSpec,
    repository: ExportRepository | None = None,
    timeout: float = 30.0,
    progress: Callable[[ProgressEvent], None] | None = None,
) -> ExportPlan
```

`plan()` returns the exact state-output relation and reports which state fingerprints
are reusable or missing. An exact prepared export avoids notebook startup.
Otherwise, planning runs the notebook's initial autorun to inspect its baseline
and dependencies.

`timeout` must be a positive finite number. It bounds managed server startup,
transport inactivity, and each repository lock wait. A caller-supplied repository
stays caller-owned. A repository opened by `plan()` closes before the call
returns.

### `ExportPlan`

`ExportPlan` is an immutable record:

| Field                  | Meaning                                                            |
| ---------------------- | ------------------------------------------------------------------ |
| `identity`             | SHA-256 over producer, output-plan, and spec identities            |
| `document_sha256`      | Authored notebook document identity                                |
| `producer_sha256`      | Notebook plus producer environment identity                        |
| `output_plan_sha256`   | Identity of the authored output declarations                       |
| `spec_sha256`          | Identity of the complete authored `ExportSpec`                     |
| `default_alias`        | Authored default state name                                        |
| `default_fingerprint`  | SHA-256 of the complete input vector selected by the default alias |
| `inputs`               | Sorted inferred input names                                        |
| `states`               | Normalized `PlannedState` records                                  |
| `outputs`              | Ordered published output names                                     |
| `reusable_states`      | Reusable state fingerprints                                        |
| `missing_states`       | State fingerprints that need preparation                           |
| `observation_revision` | Repository observation revision used by the plan                   |
| `observations`         | `ObservedState` records projected to the plan inputs               |
| `exact_reuse`          | Whether one matching prepared export supplied the plan             |
| `optional_outputs`     | Sorted outputs that may be unavailable in a state                  |
| `index_budget`         | `IndexBudget` lower bound of the index this plan writes            |

Each `PlannedState` has sorted `aliases`, a complete immutable `inputs` mapping,
and its `fingerprint`. `plan.state_fingerprints` returns every normalized
fingerprint.

```python
plan.matches(notebook_export: NotebookExport) -> bool
plan.to_dict() -> dict[str, object]
export_plan_identity(
    *, producer_sha256: str, output_plan_sha256: str, spec_sha256: str
) -> str
output_plan_sha256(spec: ExportSpec) -> str
```

`marimo_export.planning.IndexBudget` reports `index_values` and `index_bytes`
beside the `max_index_values` and `max_index_bytes` limits. Each count is the
fewest JSON values or bytes the written `index.json` contains. It counts every
state output at the cheapest entry that output can write: the cheapest
descriptor, or an unavailable output when the output is in `optional_outputs`.
Outputs with assets or large inline values write more. `plan()`, `prepare()`,
`build()`, and capture raise `NotebookExportError` with `export_invalid` when
either lower bound exceeds its limit. The error `details` carry `index_values`
and `max_index_values`, or `index_bytes` and `max_index_bytes`.

`matches()` compares the spec, default, notebook, input and output names,
aliases, fingerprints, and complete input vectors. The identity helpers live in
`marimo_export.planning`.

## `prepare()`

```python
prepare(
    source: str | os.PathLike[str],
    *,
    spec: ExportSpec,
    repository: ExportRepository | None = None,
    timeout: float = 30.0,
    progress: Callable[[ProgressEvent], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> PreparedExport
```

`prepare()` returns a leased immutable export generation. Exact reuse
returns before starting a notebook. Missing work starts one owned notebook
session, prepares every missing state, commits the complete generation, and
closes the owned process tree.

Use the returned handle as a context manager:

```python
with prepare("report.py", spec=spec) as prepared:
    notebook_export = prepared.open()
    result = prepared.write("dist/report", replace=True)
```

When `repository` is absent, `PreparedExport` owns the repository until the
handle closes. A supplied repository stays caller-owned. `cancelled` is checked
between bounded preparation phases and while waiting for a preparation
reservation or the repository maintenance lock. Cancellation raises an execution
error with code `preparation_cancelled` and preserves the previous committed
generation.

Preparation operations for the same repository identity are serialized across
threads and processes. A waiter uses `timeout` as the reservation-acquisition
deadline. When the active operation commits first, the waiter rechecks the
repository and can return that exact generation without starting another
notebook. Reservation timeout raises the public `RepositoryBusyError` base with
code `repository_reservation_timeout`.

Operations on one repository also share its maintenance lock for lookups,
staging, and commits, whatever their identity. Each lock wait is bounded by the
same `timeout`. A holder that outlasts it raises `RepositoryBusyError` with code
`repository_busy`. Both kinds of wait emit one `repository_wait_started` event
when they start.

Each reservation carries a monotonically increasing fencing token. Loss of the
reservation removes commit authority. A later state or generation commit then
raises the public `RepositoryError` base with code `repository_fence_stale`,
preserving the current committed generation. The acquisition timeout does not
limit the duration of a reservation after it has been acquired.

## `build()`

```python
build(
    notebook: str | os.PathLike[str],
    *,
    spec: ExportSpec,
    output: str | os.PathLike[str],
    repository: ExportRepository | None = None,
    timeout: float = 30.0,
    replace: bool = False,
    progress: Callable[[ProgressEvent], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> ExportResult
```

`build()` preflights `output`, calls `prepare()`, writes and verifies the
notebook export, then closes the prepared handle. Preflight happens before
notebook execution. An existing destination raises `NotebookExportError` with
code `destination_exists` unless `replace=True`.

`cancelled` applies through preparation. Once writing begins, the writer stages,
verifies, and commits the destination without another cancellation callback.

Replacement uses a staged sibling directory and rollback. A successful commit
replaces the complete destination tree, including permitted root sidecars that
exist only in the old directory. Keep application-owned files outside that
destination.

The operation can return a warning when parent-directory synchronization or
cleanup of the retired destination fails.

## `PreparedExport`

`prepare()`, `capture()`, and `ExportRepository.prepared()` return
`PreparedExport`. Callers cannot construct it directly.

Properties:

```python
prepared.identity: str
prepared.plan: ExportPlan
prepared.path: Path
prepared.reused: bool
prepared.prepared_states: tuple[str, ...]
prepared.reused_states: tuple[str, ...]
prepared.cache_activity: CacheActivity
```

`identity` is the SHA-256 of the export generation's exact canonical
`index.json`. `reused` means the complete prepared export was reused.
`reused_states` can also contain state-level reuse during a preparation that was
not an exact export reuse.

Methods:

```python
prepared.open() -> NotebookExport
prepared.asset(relative: str) -> PreparedAsset
prepared.manifest(
    export_url: str,
    *,
    state: str | Mapping[str, object] | None = None,
    refresh_interval_ms: int | None = None,
) -> dict[str, object]
prepared.to_dict() -> dict[str, object]
prepared.write(
    output: str | os.PathLike[str],
    *,
    replace: bool = False,
    progress: Callable[[ProgressEvent], None] | None = None,
) -> ExportResult
prepared.renew() -> None
prepared.close() -> None
```

`open()`, `path`, `asset()`, `renew()`, and `write()` verify the required
repository files while the lease is alive. `renew()` is an immediate lease
liveness and `index.json` integrity check. The repository heartbeat owns catalog
expiry renewal. Keep the `PreparedExport` open while using a `NotebookExport`
returned by `open()`.

`PreparedAsset` gives file-scoped access through an independently owned lease on
the complete export generation. It can outlive its parent `PreparedExport`, and
one open asset keeps that whole generation protected from retention. Close it
after the response or file consumer finishes.

The handle exposes `path`, `size`, `read_bytes()`, and idempotent `close()`.
Accessing `path` verifies the file at that point and returns a filesystem path.
The code that opens the path owns any later filesystem race. `read_bytes()`
opens and verifies the returned bytes in one operation.

Calls that need files raise `RepositoryError` after close or lease loss.
Integrity changes raise `IntegrityError`. `close()` is idempotent.

[Delivery and publications](delivery-and-publications) defines prepared
manifests and application-level retention.

## Narrow protocol records

Several focused modules export records used between the high-level producer and
its capture protocol:

| Record                                        | Fields                                                                                           | Reachability from high-level calls                                                                                                                        |
| --------------------------------------------- | ------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `CaptureLimits` from `marimo_export.limits`   | `max_asset_bytes`, `max_closure_bytes`                                                           | High-level `prepare()`, `build()`, and `capture()` apply the fixed 64 MiB asset and 512 MiB closure defaults. They do not accept this record as an option |
| `CacheSummary` from `marimo_export.result`    | `hits`, `misses`                                                                                 | Validates cache counts carried by the capture bridge. Public producer results expose the classified `CacheActivity` record                                |
| `StateRunTimings` from `marimo_export.result` | `states` and setup, dependency execution, UI update, output materialization, and cleanup seconds | Validates state-run timing data carried by the capture bridge. It is not returned by the high-level producer result                                       |
| `PhaseTimings` from `marimo_export.result`    | total, capture, export write, state run, and optional server lifecycle seconds                   | Public construction record with no high-level producer return path                                                                                        |

`marimo_export.limits` also exports the bounds of the export format:
`MAX_NAME_BYTES` (255 UTF-8 bytes for a state or output name), `MAX_STATES`
(10,000 states), `MAX_EXPORT_ASSET_BYTES` (64 MiB for one asset), and
`MAX_EXPORT_CLOSURE_BYTES` (512 MiB for a complete export). A host that writes
specs or checks exports can validate against the same values.

These records validate nonnegative counts and finite nonnegative durations.
`CaptureLimits` accepts positive safe integers no larger than the fixed producer
limits. Use `PreparedExport.cache_activity`, `ExportResult.cache_activity`, and
`ProgressEvent.cache` for supported application cache reporting.

## Progress callbacks

Producer and staged-delivery `progress` callbacks receive ordered immutable
`ProgressEvent` values synchronously:

```text
inspection_started
plan_ready
prepared_reused
state_started
state_finished
prepared_committed
write_finished
delivery_verification_started
delivery_commit_started
repository_wait_started
```

Each event contains `kind` and optional `completed`, `total`, `state`, `cache`,
`elapsed_seconds`, and `message` fields. `to_dict()` includes every field and
uses `None` when a field does not apply.

`ProgressKind` is the type alias for the ten supported `kind` strings.

| Event                           | Fields and timing                                                                                                                                                                           |
| ------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `inspection_started`            | Emitted before file inspection and for every live plan or capture. Exact prepared-export reuse omits it.                                                                                    |
| `plan_ready`                    | `completed` is the reusable-state count and `total` is the normalized-state count.                                                                                                          |
| `prepared_reused`               | Emitted by `prepare()` and `capture()` for exact export reuse, with both counts equal to the normalized-state count.                                                                        |
| `state_started`                 | `state` is the primary alias. `completed` includes reused and captured states. `total` counts all unique planned states.                                                                    |
| `state_finished`                | Advances the same complete-plan count and adds this state's cache activity and execution time.                                                                                              |
| `prepared_committed`            | Emitted after the complete export generation commits.                                                                                                                                       |
| `write_finished`                | Emitted after destination writing and verification, with write duration.                                                                                                                    |
| `delivery_verification_started` | Emitted before a staged application verifies its nested exports and outer tree.                                                                                                             |
| `delivery_commit_started`       | Emitted after staged verification and the commit guard, before final revalidation and destination mutation.                                                                                 |
| `repository_wait_started`       | Emitted once each time a repository operation finds the maintenance lock or the export's preparation reservation held. `message` is human-readable text naming the lock or the reservation. |

`repository_wait_started` can precede any repository operation in a producer
call, so it can appear between any two events. An exact `prepare()` or
`capture()` reuse path emits `plan_ready` and `prepared_reused` before a later
write. An exact `plan()` reuse emits
`plan_ready`. A path with missing work emits state events and
`prepared_committed`.

```python
ProgressEvent(
    kind: ProgressKind,
    completed: int | None = None,
    total: int | None = None,
    state: str | None = None,
    cache: CacheActivity | None = None,
    elapsed_seconds: float | None = None,
    message: str | None = None,
)
CacheActivity(
    authored_hits: int = 0,
    authored_misses: int = 0,
    projection_hits: int = 0,
    projection_misses: int = 0,
)
```

`CacheActivity` reports effective marimo computation-cache decisions for states
that executed during this producer operation:

| Field               | Count                                                                       |
| ------------------- | --------------------------------------------------------------------------- |
| `authored_hits`     | Non-projection cell attempts restored from cache in executed state children |
| `authored_misses`   | Non-projection cell attempts executed in state children                     |
| `projection_hits`   | Requested output receipts restored from cache                               |
| `projection_misses` | Requested output receipts produced live, including forced live output work  |

The counters exclude exact prepared-export reuse and prepared-state reuse. An
exact prepared-export reuse returns four zero counters. Zero therefore does not
mean that the notebook has no cacheable cells. `to_dict()` returns the four
nonnegative fields. Exceptions raised by the callback propagate to the producer
call.

A producer progress callback cannot roll back the step it reports. A
`state_finished` event follows the prepared-state commit. A
`prepared_committed` event follows the generation commit. A `write_finished`
event follows destination commit and verification. An exception from one of
those callbacks leaves the preceding durable state available even though the
producer call raises.

`StagedDelivery.commit()` emits its two delivery events before destination
mutation. A callback exception therefore preserves the previous destination.
Use `guard` for application preconditions such as cancellation or source
revision checks. The returned `DeliveryResult` is the terminal signal after the
new application directory becomes visible.

## `ExportResult` and warnings

`build()` and `PreparedExport.write()` return immutable `ExportResult` records:

| Field             | Type or meaning                                                      |
| ----------------- | -------------------------------------------------------------------- |
| `path`            | Absolute committed destination                                       |
| `identity`        | SHA-256 of exact canonical `index.json` bytes                        |
| `plan`            | Resolved `ExportPlan`                                                |
| `reused`          | Exact prepared-export reuse                                          |
| `prepared_states` | Fingerprints prepared by this operation                              |
| `reused_states`   | Fingerprints reused by this operation                                |
| `cache_activity`  | `CacheActivity` observed for work that ran                           |
| `assets`          | Unique asset count                                                   |
| `asset_bytes`     | Bytes across unique assets                                           |
| `index_bytes`     | Canonical index byte count                                           |
| `verification`    | `VerificationResult` for the committed export                        |
| `warnings`        | `ExportWarning` values for the committed export                      |
| `elapsed_seconds` | Write duration                                                       |
| `unavailable`     | Optional output names mapped to the number of states without a value |

`result.to_dict()` returns the same nested shape used by CLI JSON output.

The CLI prints each `unavailable` count in its human summary and warns when an
optional output is unavailable in every state, which usually points to a
selector typo or a stop condition that always holds.

An `ExportWarning` contains `code`, `message`, detached mutable portable
`details`, and `to_dict()`:

| Code                                 | Meaning                                                                                      |
| ------------------------------------ | -------------------------------------------------------------------------------------------- |
| `output_read_only`                   | A read-only output's tables cannot call Python. `details` names `output` and its `functions` |
| `export_parent_sync_failed`          | The destination is visible, but its parent directory entry was not synchronized              |
| `retired_destination_cleanup_failed` | The destination is visible, and the previous tree remains beside it                          |

Use [Read and verify exports](reader) after writing the notebook export, or
[Sessions and inspection](sessions-and-inspection) to prepare from a running
session.
