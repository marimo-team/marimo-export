# Execution and caching

marimo-export executes missing normalized states through marimo, commits their
portable prepared-state artifacts, and reuses marimo's native lazy cache. The
package adds export policy around that cache through a contained compatibility
adapter.

## Ownership boundary

| Behavior                                      | Owner                 |
| --------------------------------------------- | --------------------- |
| Reactive graph and topological execution      | marimo                |
| Cell hash and cache key                       | marimo                |
| Cache block name for producer dependencies    | marimo-export         |
| Cache store backend and persistence           | marimo                |
| Lazy value serialization and restoration      | marimo                |
| Cache signing and verification                | marimo                |
| State relation and missing-state selection    | marimo-export         |
| Transient output leaves                       | marimo-export         |
| Native cache activity reporting               | marimo-export adapter |
| Recorded native return to output descriptor   | marimo-export adapter |
| Portable prepared-state and export repository | marimo-export         |

## Upstream caching foundation

marimo's [caching API](https://docs.marimo.io/api/caching/) defines the
author-facing `mo.cache`, `mo.lru_cache`, and `mo.persistent_cache` APIs plus the
notebook-wide automatic cell cache. marimo-export integrates with the automatic
cell-cache path. An owned producer copies the notebook byte for byte and starts
marimo with `--config runtime.cache_cells=true`. This launch setting applies
even when the project's or notebook's configuration disables automatic cell
caching. State-child graphs enable caching in their runtime configuration. Borrowed parent sessions retain their application-owned policy.

The SciPy 2026 article [Content-Addressed Caching for Reactive
Notebooks](https://dmadisetti.github.io/scipy_proceedings_2026/) supplies the
design rationale for graph-derived keys, typed cache blobs, and cached
WebAssembly delivery:

- Cache keys combine compiled cell behavior with content-addressed references.
- A reference that cannot be addressed directly contributes its producing
  parent cell's hash, forming a Merkle dependency graph.
- Per-definition manifests and typed blobs separate cache identity from stored
  values.
- Cached WebAssembly exports carry native manifests and blobs so browser Python
  can derive the same keys and restore values.

The loader applies its configured verification policy and loads
every resolvable referenced definition and return value before skipping the cell
body. Values whose required module is unavailable can remain as stubs and cause
live recomputation when a consumer needs them.

marimo-export preserves those upstream decisions. It adds graph-scoped execution
policy needed to prepare an explicit state-output relation, flushes pending
native writes, reads the selected return from the bytes marimo's loader
restored or saved, and translates supported returns into package-owned output
descriptors. Marimo remains authoritative for the cache key, manifest, blob,
codec, signature, and restoration behavior. A native cache entry is the stored
form of every export output.

```mermaid
flowchart LR
    scheduler["marimo reactive scheduler"] --> lookup["Native cache key and lookup"]
    lookup --> execution["Execute miss or hydrate hit"]
    execution --> native["Native manifest and value blobs"]
    native --> store["Recording cache store"]
    store --> output["OutputDescriptor and prepared-state artifact"]
```

The export repository stores prepared-state artifacts after Marimo has executed
or restored the notebook cells that produce them. Marimo's native store remains
the computation cache.

## Exact supported adapter

The workspace tests notebook preparation against the released marimo wheel
selected by its root dependency constraint.
`_marimo/compat/release.json` records:

- the marimo distribution version and source commit
- source SHA-256 digests for the private cache symbols the package subclasses
  or calls, and for `hash_module`, which digests exporter callable code for
  exporter identities
- the manifest schema fields a return receipt reads and the Polars lazy stub
  loaders

`_marimo/compat/cache/probe.py` checks the installed distribution version,
cryptography support, private function sources, receipt schema, Polars stub
loaders, and the tensor encoder before adapter construction. A mismatch raises
`CompatibilityError` with code `marimo_incompatible`.

Applications can inspect the boundary before loading a notebook:

```python
from marimo_export.diagnostics import marimo_compatibility

check = marimo_compatibility()
print(check.status, check.details)
```

## Stable cache port

`_marimo/capabilities.py` exposes package-owned records and protocols.
`CachedStateExecutor.execute_state()` accepts a normalized state, execution
plan, prepared exporters, and producer identities. It returns `StateExecution`
with:

- native receipts for every available output
- unavailable entries for optional outputs without a value
- scoped control bindings
- authored and projection cache activity
- state-run timings

`NativeCacheReturn` represents a verified scalar, NumPy array, Arrow table, or
BlobAsset return. It carries no Marimo loader, store, schema, graph, stub, or
cache-key object.

The execution adapter translates these records into export descriptors before
repository, CLI, and browser consumers see them. Private Marimo objects remain
under `_marimo/compat`.

## Private cache adapter

`_marimo/compat/cache` separates each private responsibility:

| Module         | Responsibility                                                  |
| -------------- | --------------------------------------------------------------- |
| `probe.py`     | Validate the exact supported private contract                   |
| `patch.py`     | Own one reversible lease over process-global Marimo cache hooks |
| `store.py`     | Record selected returns and apply forced misses to cell lookups |
| `scope.py`     | Scope live cells, the cache block, and activity to one graph    |
| `loader.py`    | Run native lazy deserialization on the kernel thread            |
| `lifecycle.py` | Apply the scope to each cell and recreate session-bound values  |
| `barrier.py`   | Flush pending native cache writes at execution boundaries       |
| `receipts.py`  | Decode one output's return from the bytes recorded for its run  |
| `host.py`      | Keep UI, Polars, and tensor cache restore compatible in hosts   |

`_marimo/composition.py` runs the cache probe before constructing
`PrivateKernelRuntime`. Code outside `_marimo/compat` and named composition
roots imports neither cache modules nor private Marimo modules.

## Cache store and lifecycle

For a tracked graph, `ScopedCachedLifecycle` opens a `SequentialLazyLoader`
on the environment's named cache block. Marimo selects the backing store and
signing policy. The loader wraps the selected store to record the bytes of a
requested output and force a lookup miss for a cell that must run live.

`CellAccess` identifies the lookup or save for one cell. The loader carries
that context into its write worker. Native cache lookup, key construction,
manifest handling, and serialization remain with marimo.

The first managed or borrowed lease installs `ScopedCachedLifecycle` and
retains marimo's lifecycle class. The last close restores it. A competing
replacement raises `marimo_cache_patch_conflict`. Borrowed child runs
serialize while they hold the lease.

## Graph-scoped policy

`cache/scope.py` registers one `GraphScope` per owned graph by exact graph
identity. `ScopedCachedLifecycle` looks the scope up for each cell and keeps
marimo's native lifecycle for a graph without one.

For an owned export graph, the adapter can:

- select a native cache block for the graph's frozen producer dependencies
- record whether marimo restored or ran each authored and projection cell
- rerun the cells that the execution plan names live
- turn a hit containing an unavailable UI or unhashable stub into a live run
- recreate cells that define `mo.state` so getters and setters belong to the
  current session
- retain the native bytes of each output cell for receipt extraction

Graph scopes are registered and removed through context managers. Forced cells
exist only inside one active scope.

### The execution plan names live cells

`ExecutionPlan` derives two live sets from its planned outputs:

| Set                          | Members                                                                                              | Reason                                                                                                           |
| ---------------------------- | ---------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `ExecutionPlan.live_cells`   | Authored owner cell ID of each complete-cell output                                                  | Console records are uncached side effects                                                                        |
| `ExecutionPlan.live_outputs` | Name of each output whose `ExporterDefinition` is live: `anywidget.bundle` and every custom exporter | Custom callables can read undeclared state, and the AnyWidget bundle captures the current session's widget model |

`compat/execution.py` maps owner cell IDs and output leaves to runtime cell
IDs and passes the forced cells of each phase to `force_cache_misses`. The
store answers a forced cell's lookup as absent, so marimo skips restoration,
runs the cell, and saves its result under the same key. Output receipts read
the fresh entry. The live rule stays in
`exporters/_definitions.py`. Leaf source is the same for live and cached
outputs, so the live sets change no native cache key. UI and `mo.state` cells
rerun through the lifecycle adapter described above, and every other output
leaf follows Marimo's native hit or miss.

### Dependency identity selects the cache block

`_environment.py` fingerprints the distribution closure and local module
sources reachable from the notebook's imports, as described in
[Producer environment sources](identities-and-protocols.md#producer-environment-sources).
The authored notebook stays out of that digest. Marimo hashes notebook cells and
their reactive references individually, so a notebook edit that keeps the import
set preserves reusable computations.

The managed parent freezes this dependency identity before its initial autorun.
State children reuse that identity. A borrowed child freezes the identity from
its runtime filename. `GraphScope.block_name` names the native cache block
`marimo_export_<environment>`. The managed graph and its children therefore
share entries for matching dependencies. Marimo builds each entry's key
inside that block.

Changing an imported helper's source or a distribution in the import closure
selects a new block. State vectors and output declarations stay outside this
dependency digest so that different states and views can reuse authored
cells. Marimo still hashes each cell's effective inputs.

Explicit `mo.cache` and `mo.persistent_cache` calls retain their authored key and
reference boundaries. Pass changing source or data revisions as referenced values
or cached function arguments when they determine freshness.

## Cache activity counts executed child work

`CacheActivity` records effective marimo cache decisions for cells that entered
a missing-state child run:

- `authored_hits` and `authored_misses` count non-projection cell attempts.
- `projection_hits` and `projection_misses` count the requested output receipts
  returned by the capture bridge.
- A forced live run counts as a miss even when the store holds an entry for the
  cell.
- A hit that marimo restores and then runs live counts as a miss. This covers
  cells that define UI elements, unavailable stubs, and `mo.state`.

The private `CacheLog` tracks output and snapshot-token cells together.
The bridge reports projection counts from output receipts, so its public counts
exclude snapshot-token attempts. Keep that distinction when interpreting internal
execution diagnostics.

Exact prepared-export reuse and prepared-state reuse execute no child work and
therefore add no cache activity. Zero counts can mean repository reuse. They do
not prove that the notebook contains no cacheable cells.

## Sequential lazy loader

`SequentialLazyLoader` subclasses Marimo's native `LazyLoader`. It reads an
entry's blobs in order on the calling thread, where marimo's loader starts one
worker thread per blob. The cell's store access therefore applies to every
read, and each deserializer runs on the kernel thread for runtimes that cannot
enter safely from cache workers.

The adapter keeps Marimo's store, manifest, blob hash, signing, missing-data,
and unreadable-data behavior. Signature failures remain authoritative. Missing
or unreadable blobs follow native incomplete-cache behavior.

## Write barriers and receipt extraction

Marimo may serialize lazy-cache values in background workers. The adapter adds
one early post-execution hook to managed kernels and calls
`flush_active_caches()` at receipt boundaries. A dependent state therefore sees
the completed native write.

`CellTraffic` holds the native bytes of one output cell for one run: the
manifest key its lookup read, the bytes that lookup read, and the bytes its
save wrote. Receipt extraction:

1. flushes native writes
2. selects the bytes marimo's loader read for a restored cell, or the bytes it
   wrote for a cell that ran
3. parses the manifest JSON for `meta.return_value` and `meta.blob_hashes`
4. compares an inline scalar with the live value and Python type
5. takes a referenced return blob from the same recorded bytes
6. compares the blob with the manifest digest when the manifest records one
7. returns a package-owned `NativeCacheReturn`

Marimo applies the runtime's cache verification setting before restoring a
cell. It stores blob digests in signed manifests. Export receipts compare a
digest when present and compute the content digest for the portable export.
Cache signature verification defaults to `off`. Setting `cache.verification`
to `on` in trusted user configuration recomputes entries that cannot be
verified. Setting it to `strict` raises an error for such entries. See
[cache trust](../../docs/concepts/integrity-and-trust.md#cache-signing-and-verification)
for the configuration.

## Interactive host compatibility

`marimo_export.integration.keep_cached_cells_compatible()` installs the cache
repairs required by an interactive host process. The host retains the returned
release callback for its kernel lifecycle. Private host repair imports and
mutations remain in `marimo_export._marimo.compat.cache.host`.

The host lease owns two pinned Marimo seams:

- restored UI-definition detection for cached composite values
- contiguous tensor bytes for Polars values

`cache/host.py` reference-counts equivalent leases and coordinates mutation with
the main cache patch owner. Polars values use Marimo's native Arrow IPC loader.
The last close restores the native UI check and tensor encoder values still
owned by marimo-export. Foreign mutation raises `marimo_cache_patch_conflict`.

## Child execution

Each complete state runs in an in-memory Marimo child graph containing:

- one copied set of authored notebook cells, with selected ordinary assignments
  rewritten in their owning cells
- one complete state fingerprint cell
- registry update commands for selected UI inputs
- transient snapshot-token cells when an output needs one
- one deterministic leaf per requested output

The child runs the dependency closure in topological phases. UI-defining cells
receive accepted upstream inputs before dependent controls are constructed. A
final phase runs the remaining available authored cells, preserving notebook
failure semantics beyond the projected cells.

Projection leaves carry notebook, producer, implementation, output-plan, and
snapshot identity in their deterministic source. A changed identity changes the
Marimo cell hash and native cache key through Marimo's own hashing path.

State children enable native cell caching locally so every output has a native
cache entry. Marimo decides authored-cell validity from cell code,
content-addressed references, dependency hashes, registered side effects, and
the configured native store. Complete-cell owners run live because their
contract includes console messages, which Marimo documents as uncached side
effects. Cells that create UI elements or `mo.state` also run live so their
session identity remains current.

Notebook code must register external file dependencies through
`mo.watch.file`. Other external systems need an author-owned Marimo cache key or
side-effect boundary. The dependency identity covers imported distributions and
local module sources. Data files need `mo.watch.file`, and network responses
need an authored marimo cache key.

Read [marimo integration](marimo-integration.md) for transient assignments,
output recording, replay closure, exporter preparation, transfer tickets, and
process ownership.

## Validation

Changes to this boundary require:

- exact release and source-drift probe tests
- reversible lifecycle patch and overlapping lease tests
- unrelated graph and unscoped store call isolation tests
- cache block, forced miss, and recorded traffic tests against marimo's loader
- missing, corrupt, digest-mismatch, and unavailable-value receipt tests
- cache write-barrier and cleanup tests
- warm owned build and borrowed capture
- producer identity and mid-capture source-drift tests

Run `marimo-export doctor` before a live reproduction when the adapter fails to
load.
