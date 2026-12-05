---
title: "Hosts and adapters"
description: "How marimo-export connects to owned and borrowed Host Protocol v1 servers and binds capability drivers."
---

# Hosts and adapters

marimo-export runs notebooks through a **host**: a local server that speaks [Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md), marimo's HTTP API for starting a notebook runtime, running cells, and reading results. The client talks to it over authenticated loopback HTTP and [server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html) (SSE, a one-way HTTP stream that delivers snapshots and live updates). `open_host()` launches one:

```python
from marimo_export.host import open_host

async with open_host("report.py") as (host, (notebook_id,)):
    await host.start(notebook_id)
    await host.run_cells(notebook_id)
    print(await host.operations(notebook_id))
```

Leaving the `async with` block cancels unfinished runs started by the client, terminates the launched process tree, and deletes the temporary private notebook copy.

## Owned hosts vs borrowed hosts

A host serves one or more notebooks. marimo-export either launches the host itself or attaches to one that another process started:

| Aspect                  | Owned host                                                                                 | Borrowed host                                                                                                                   |
| ----------------------- | ------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------- |
| How started             | Launched by `open_host()`, `record_notebook()`, or `marimo-export record`                  | Already running in another process, listed by `discover_hosts()` and opened with `HostClient.from_record()` or `connect_host()` |
| Private copy            | Copies the project folder by default (`copy=True`) so authored files stay untouched        | Uses the host's live notebook directly                                                                                          |
| Ordinary inputs         | Allowed on the private copy (`host.owns(notebook_id)` is `True`)                           | Rejected with `HostError("forbidden")`                                                                                          |
| Cleanup and restoration | Stops the process tree and deletes the copy on exit (`restore=False` in `record_notebook`) | Leaves the host running and restores changed controls to the baseline (`restore=True`)                                          |

## Adapters and driver slots

Host Protocol v1 defines runtime lifecycle, cell runs, document edits, and event streams. Capabilities beyond the core protocol bind through **adapters** (`HostAdapter`) into four narrow **driver** slots on `HostDrivers`:

| Slot        | Driver protocol        | Responsibility                                                                     |
| ----------- | ---------------------- | ---------------------------------------------------------------------------------- |
| `inputs`    | `InputDriver`          | Discover controls, read their current values, and write frontend control values    |
| `overrides` | `SourceOverrideDriver` | Plan and rewrite defining cell source for ordinary inputs                          |
| `values`    | `ValueReader`          | Validate read requests and read revision-stamped variable values and media handles |
| `resources` | `ResourceReader`       | Find and fetch files referenced by cell outputs and reads                          |

`resolve_drivers()` resolves each slot independently in priority order:

1. Explicit `drivers` passed to the call or `HostClient` win first.
2. Registered adapters (per call, on the client, via `register_adapter()`, and from the `marimo_export.adapters` Python entry-point group) run in descending `priority` order.
3. The built-in `MarimoAdapter` (priority `0`) runs last. It binds only when the notebook runtime reports a `marimo_version` or the host discovery record names it `marimo`, so non-marimo hosts never receive marimo Python code.

A closed slot stays closed. When a higher-priority adapter binds a `ClosedDriver` into a slot, lower-priority adapters cannot claim it:

- `DeniedDriver(operation)` closes a slot that the host offers in `capabilities.offered` while the notebook withholds it from `capabilities.permitted`. Every operation raises `HostError("forbidden", status=403)`.
- `UnsupportedDriver(operation)` closes a slot the host cannot serve at all. Every operation raises `HostError("unsupported-operation", status=501)`.

Next: work with a live session in [Use a running notebook](../guide/live-notebooks) or look up every method and adapter protocol in [Host client and adapters](../reference/python/host-client).
