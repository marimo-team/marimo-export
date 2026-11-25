# Architecture

The recorder collects notebook results through the [marimo host protocol](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md).
For a chart at slider values 2 and 5, the client can start an owned host,
run the notebook, and write each requested value to the control. The
recorder selects the chart cell's display or reads the chart variable in a
requested media type. The browser later reads the recorded bytes from
static files.

```text
notebook environment
  marimo host: document, reactive execution, computation cache
       |
       | HTTP requests and event streams
       v
host client -> state driver -> state capture -> staged recording
                                    |                 |
                            application extension    verify and publish
                                                      |
                                               recording.json
                                           /                   \
                                      Python reader       browser reader
```

## Owners

Python paths below are relative to
[`packages/python/src/marimo_export/`](../packages/python/src/marimo_export/).

| Boundary               | Source                                                                                                  | Contract                                                                                                                    |
| ---------------------- | ------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| Process and connection | [host](../packages/python/src/marimo_export/host/)                                                      | Discover or own a host. Read snapshots, check grants, submit requests, and release streams and owned processes.             |
| State space            | [spec.py](../packages/python/src/marimo_export/spec.py)                                                 | Expand named rows and matrices, validate portable input values, and identify the default alias.                             |
| Input transitions      | [recorder/_states.py](../packages/python/src/marimo_export/recorder/_states.py)                         | Complete input vectors, apply ordinary overrides or control updates, check revisions, and restore the baseline.             |
| Output capture         | [recorder/_capture.py](../packages/python/src/marimo_export/recorder/_capture.py)                       | Select authored output and console records, materialize named reads and referenced files, and check the completed snapshot. |
| Publication            | [recorder/_record.py](../packages/python/src/marimo_export/recorder/_record.py)                         | Stage members, run application callbacks, verify the closure, and commit the complete directory.                            |
| Durable data           | [recording](../packages/python/src/marimo_export/recording/) and [browser reader](../packages/browser/) | Parse the manifest, resolve an alias or complete vector, and check each state or media member when read.                    |
| Application            | [Extension contract](../protocols/recording/README.md)                                                  | Own view grants, render jobs, local UI, and the interpretation of extension data.                                           |

## Capturing a state

The driver resolves sparse rows against one captured baseline. For each
distinct vector, it applies ordinary input edits to the owned copy first,
then discovers the controls at that state and applies their frontend values.
An edit carries the defining cell's current etag, a host-supplied identifier
for its revision. Control writes also check the runtime and the observed
control binding. A conflicting author edit can interrupt capture or
restoration.

The state snapshot retains structural records for authored cells. A
selected output or console item names an execution, which names its owning
cell. A named read separately records the variable, selector, requested
media types, and the revision the host returned. If the host currently
retains a failed cell execution, a book can record its outcome. Failure to
obtain a requested read fails capture.

A per-state extension callback sees the captured inputs and state. It can
add media through the same writer, then return its application records. The
recorder checks notebook and widget state after the callback. Concurrent
writes by independent clients can cause a conflict even when the host
accepted the individual operations.

## Publishing and reading

[Recording v1](../protocols/recording/README.md) defines the manifest, state
documents, media references, and extension envelopes. A state document and a
media file each have a SHA-256 content digest. Input equality uses
[portable JSON](architecture/portable-json.md). An alias selects a complete
input vector, and its manifest entry names the state document to read.

The recorder restores inputs and verifies the staged recording before the
destination becomes visible. A capture or extension error preserves the
previous destination. A successful replacement followed by a parent sync
or retired-directory cleanup error produces a publication warning.

Opening a recording reads its manifest. Accessing a state or media reference
checks its size and digest. Full verification visits the referenced closure,
including extension media, while counting shared files once. Callers set
byte budgets for the manifest, individual members, and the complete closure.

## Trust boundaries

A live host runs Python with the filesystem, credentials, and network
access of its process. A private notebook copy isolates document edits.
Native cache files belong to marimo. Recording verification checks the bytes
the publisher named in the manifest. The consuming application authenticates
the publisher, protects delivery and decides whether to render active
content. See the [security policy](../SECURITY.md) and
[host communication](architecture/live-transport-and-processes.md).

Run the [focused tests](validation.md) for each boundary a change crosses.
