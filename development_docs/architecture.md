# Architecture

`marimo-export` is a host-agnostic recording platform for
[Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md)
servers, which run notebooks behind authenticated HTTP and
[server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html).
For a chart at slider values 2 and 5, the client
can launch an owned host through a `HostLauncher`, run the notebook, and write
each requested control value through the notebook's bound `InputDriver`. The
recorder selects the chart's cell output or performs a named read of the chart
variable through the bound `ValueReader`. Python and browser readers later open
the verified static files after the host exits.

```text
notebook environment
  Host Protocol v1 server: document, reactive execution, computation cache
       |
       | HTTP requests and event streams
       v
host client + HostAdapter/HostDrivers -> state driver -> state capture -> staged recording
                                                              |                 |
                                                          extension        verify and publish
                                                                                |
                                                                         recording.json
                                                                     /                   \
                                                                Python reader       JS/browser reader
```

## Owners

Python paths below are relative to
[`packages/python/src/marimo_export/`](../packages/python/src/marimo_export/).

| Boundary                   | Source                                                                                                                                                                                                                                                        | Contract                                                                                                                                                                                                                         |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Process and connection     | [host](../packages/python/src/marimo_export/host/)                                                                                                                                                                                                            | Core Host Protocol v1 client (`HostClient`), `HostLauncher` / `SubprocessLauncher`, private copies, and discovery.                                                                                                               |
| Capability binding         | [host/experimental.py](../packages/python/src/marimo_export/host/experimental.py), [host/\_adapters.py](../packages/python/src/marimo_export/host/_adapters.py), and [host/\_marimo_adapter.py](../packages/python/src/marimo_export/host/_marimo_adapter.py) | Resolve `HostDrivers` (`inputs`, `overrides`, `values`, `resources`) across registered `HostAdapter` instances and the built-in priority-0 `MarimoAdapter`, which binds only on a marimo host. Keep `ClosedDriver` slots closed. |
| State space                | [spec.py](../packages/python/src/marimo_export/spec.py)                                                                                                                                                                                                       | Expand state rows and matrices, validate portable JSON input values, and identify the default alias.                                                                                                                             |
| Values and representations | [values.py](../packages/python/src/marimo_export/values.py)                                                                                                                                                                                                   | Parse `ReadSpec` and `ValueSelector`, apply `Transform` and `Rules` ahead of `DEFAULT_RULES`, run `represent()`, and negotiate media types using only the Python standard library.                                               |
| Input transitions          | [recorder/_states.py](../packages/python/src/marimo_export/recorder/_states.py)                                                                                                                                                                               | Complete input vectors, apply ordinary overrides or control updates through bound drivers, check revisions, and restore the baseline.                                                                                            |
| Output capture             | [recorder/_capture.py](../packages/python/src/marimo_export/recorder/_capture.py)                                                                                                                                                                             | Select authored cell output and console items, materialize named reads and referenced files, and check the completed notebook snapshot.                                                                                          |
| Publication                | [recorder/_record.py](../packages/python/src/marimo_export/recorder/_record.py)                                                                                                                                                                               | Stage members, run extension callbacks, verify the closure, and commit the complete recording.                                                                                                                                   |
| Export operations          | [operation.py](../packages/python/src/marimo_export/operation.py)                                                                                                                                                                                             | Track one export through immutable, sequenced `ExportSnapshot` records, cooperative and native cancellation, and wire event streams.                                                                                             |
| Durable data               | [recording](../packages/python/src/marimo_export/recording/) and [JS package](../packages/js/)                                                                                                                                                                | Parse `recording.json`, expose opaque `Recording`, `State`, and `MediaValue` handles, and verify each member on read.                                                                                                            |
| Application                | [Extension contract](../protocols/recording/README.md)                                                                                                                                                                                                        | Own view grants, custom adapters, render jobs, local UI, and the interpretation of extensions.                                                                                                                                   |

## Capturing a state

The recorder resolves the notebook's `HostDrivers` once through
`resolve_drivers()`. The driver resolves sparse state rows against one captured
baseline. It visits the input vector equal to the baseline first, because that
input vector needs no transition, and keeps the manifest in state-space order.
For each distinct input vector, it applies ordinary input edits on the owned
copy through `SourceOverrideDriver` first, then reads and updates controls
through `InputDriver`. An edit carries the defining cell's current etag, a
host-supplied identifier for its revision. Control writes pass an expected
`InputSnapshot` (bindings, values, revisions, runtime ID). An `InputDriver`
with `atomic_cas = True` enforces that precondition atomically on the host,
while a guarded driver (`atomic_cas = False`) checks before sending. A
conflicting author edit can interrupt capture or restoration.

The notebook snapshot retains structural records for authored cells. A
selected cell output or console item names an execution, which names its owning
cell. A named read separately records the variable, selector, requested
media types, and the revision returned by `ValueReader`. The bound
`ResourceReader` finds the notebook files that cell outputs and reads reference
and fetches them. Without one, the state keeps no files. If the host currently
retains a failed cell execution, a book can record its outcome. Failure to
obtain a requested read fails capture unless `record_read_problems=True`
and the host's problem has a status the
[read problem table](../protocols/recording/README.md#read-problems) records
(404, 406, or 413). Setup failures, such as invalid source,
nondeterminism, or a raising rule, always fail capture.

A per-state extension callback sees the captured inputs and state. It can
add media through the same writer, then return its extension records. The
recorder checks notebook and input state again after the callback.
Concurrent writes by independent clients can cause a conflict even when the
host accepted the individual operations.

## Publishing and reading

[Recording v1](../protocols/recording/README.md) defines the manifest, state
documents, media references, and extension envelopes. A state document and a
media file each have a [SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final)
cryptographic content digest. Input equality uses
[portable JSON](architecture/portable-json.md). An alias selects a complete
input vector, and its manifest entry names the state document to read.

The recorder restores inputs and verifies the staged recording before the
destination becomes visible. A caller that closes an owned host after
recording, as `record_notebook()` does, passes `restore=False` and leaves
the discarded copy at the last state. A capture or extension error
preserves the previous destination. A successful replacement followed by a
parent sync or retired-directory cleanup error produces a publication
warning.

Opening a recording reads `recording.json` and returns an opaque `Recording`.
Selecting a state returns a `State`. Reading a named read, logical file, or
extension media verifies its size and digest and returns a `MediaValue`.
Full verification visits the referenced closure, including extension media,
while counting shared files once. Callers set byte budgets for the
manifest, individual members, and the complete closure.

## Trust boundaries

A live host runs Python with the filesystem, credentials, and network
access of its process. A private notebook copy isolates document edits.
Native cache files belong to marimo. Recording verification checks the bytes
the publisher named in the manifest. The consuming application authenticates
the publisher, protects delivery, and decides whether to render active
content. See the [security policy](../SECURITY.md) and
[host communication](architecture/live-transport-and-processes.md).

Run the [focused tests](validation.md) for each boundary a change crosses.
