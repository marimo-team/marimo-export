---
title: "Hosts, caching, and adapters"
description: "How marimo-export runs owned or borrowed Host Protocol v1 servers, shares marimo's cell cache, and binds capability drivers."
---

# Hosts, caching, and adapters

How does marimo-export run a notebook without importing marimo internals? It
talks over authenticated loopback HTTP and
[server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html)
(SSE, one-way HTTP streams) to a **host** speaking
[Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md).

```python
from marimo_export.host import open_host

async with open_host("report.py") as (host, (notebook_id,)):
    await host.start(notebook_id)
    await host.run_cells(notebook_id)
    print(await host.operations(notebook_id))
```

Exiting `async with` cancels client-started runs, stops the launched process
tree, and removes the temporary private copy.

## Owned hosts vs borrowed hosts

| Aspect                  | Owned host                                                                        | Borrowed host                                                                                          |
| ----------------------- | --------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Started by              | `open_host()`, `record_notebook()`, or `marimo-export record`                     | Another process, found via `discover_hosts()` and opened via `HostClient.from_record()` / `connect_host()` |
| Private copy            | Copies the folder by default (`copy=True`) so authored files stay untouched       | Uses the live notebook directly                                                                        |
| Ordinary inputs         | Allowed (`host.owns(notebook_id)` is `True`)                                      | Rejected (`HostError("forbidden")`)                                                                    |
| Cleanup and restoration | Stops process and deletes copy on exit (`restore=False` in `record_notebook`)     | Leaves host running and restores changed controls (`restore=True`)                                     |

## Cell caching

Owned hosts can enable marimo's native
[cell cache](https://docs.marimo.io/api/caching/) to reuse unchanged cells across
recordings:

```bash
uv run marimo-export record report.py --cache-cells --plan report.plan.yaml --output dist/report
```

On marimo 0.26.0, automatic caching is off by default. Turn it on per run with
`--cache-cells` / `--no-cache-cells` (or `MarimoLauncher(cache_cells=...)`), or
per notebook in
[PEP 723 inline script metadata](https://peps.python.org/pep-0723/):

```python
# /// script
# [tool.marimo.runtime]
# cache_cells = true
# ///
```

Private copies link `__marimo__/cache` to the author folder's cache by default
(and mirror `PYTHONPYCACHEPREFIX` when set), falling back to a temporary cache
on read-only folders. Pass `--no-share-cache` or `share_cache=False` to isolate
the cache on writable folders.

Two marimo 0.26.0 caveats:

- **Matplotlib figures**: cached matplotlib figures can break cleanup in later
  cells. Pass `--no-cache-cells` for affected notebooks.
- **Console output**: cells restored from cache can have empty console output.
  Disable caching if printed text is part of your recording.

## Adapters and driver slots

Capabilities beyond core Host Protocol v1 bind through **adapters**
(`HostAdapter`) into four **driver** slots on `HostDrivers`:

| Slot        | Driver protocol        | Responsibility                                                           |
| ----------- | ---------------------- | ------------------------------------------------------------------------ |
| `inputs`    | `InputDriver`          | Discover controls, read current values, and write frontend values        |
| `overrides` | `SourceOverrideDriver` | Rewrite defining cell source for ordinary inputs                         |
| `values`    | `ValueReader`          | Validate read requests and read revision-stamped values and media        |
| `resources` | `ResourceReader`       | Find and fetch local files referenced by cell outputs and reads          |

Each slot resolves independently: explicit `drivers` first, then registered
adapters in descending `priority` order, then built-in `MarimoAdapter` (priority
`0`, which binds only on marimo hosts).

Binding a `ClosedDriver` keeps a slot closed so lower-priority adapters cannot
fall back: `DeniedDriver(operation)` raises `forbidden` (403) when the notebook
withholds an offered operation, and `UnsupportedDriver(operation)` raises
`unsupported-operation` (501) when the host lacks the capability. See
[Host client and adapters](../reference/python/host-client#capability-adapters-and-drivers)
for custom adapter registration.

Next: [Verification and trust](./integrity-and-trust).
