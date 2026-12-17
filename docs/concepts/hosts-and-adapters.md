---
title: "Hosts, caching, and adapters"
description: "How marimo-export runs owned or borrowed Host Protocol v1 servers, shares marimo's cell cache, and binds capability drivers."
---

# Hosts, caching, and adapters

marimo-export runs a notebook through a **host**, a notebook server speaking
[Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md).
The client sends authenticated HTTP requests and follows results on
[server-sent event](https://html.spec.whatwg.org/multipage/server-sent-events.html)
streams, so the installed package imports nothing from marimo.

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

|                 | Owned host                                                                    | Borrowed host                                                                                                                      |
| --------------- | ----------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| Started by      | `open_host()`, `record_notebook()`, or `marimo-export record`                 | Another process, found with `discover_hosts()` and opened with `HostClient.from_record()`, or reached by URL with `connect_host()` |
| Notebook files  | A private copy of the folder (`copy=True`), so authored files stay untouched  | The live notebook                                                                                                                  |
| Ordinary inputs | Allowed (`host.owns(notebook_id)` is `True`)                                  | Rejected with `HostError("forbidden")`                                                                                             |
| On exit         | Stops the process and deletes the copy (`restore=False` in `record_notebook`) | Keeps running and restores changed controls (`restore=True`)                                                                       |

## Hosts configured by URL

A borrowed host can run on another machine. Pass its API URL and bearer token
to `connect_host()`, and select notebooks by the IDs its catalog lists:

```python
from marimo_export.host import connect_host

host = await connect_host("https://hub.example.com/api/host/v1", token)
async with host:
    print(await host.operations("project:analysis"))
```

The URL uses `https`, or `http` on a loopback address. `http` to any other
address sends the bearer token in cleartext, so `connect_host()` raises
`ValueError` unless you pass `allow_insecure_http=True`. The client never
follows a redirect, so the token reaches only the configured host. Requests to
a remote host honor the proxy variables (`HTTPS_PROXY`, `HTTP_PROXY`,
`ALL_PROXY`, `NO_PROXY`) and the CA bundle variables (`SSL_CERT_FILE`,
`SSL_CERT_DIR`). Requests to a loopback host ignore them.

A host that starts a runtime on demand can hold a request open while the
runtime starts, then answer `503 Service Unavailable`. The client sends a GET
or a request with an `Idempotency-Key` again with the same key after the
host's `Retry-After`, while the retry can start within `timeout`. Raise
`timeout` above the host's runtime start time.

These mechanisms let marimo-export record from Host Protocol v1 implementors
such as [marimohub](https://github.com/marimo-team/marimohub), a self-hosted
notebook hub. Its catalog lists notebooks with `path: null`, and the recorder
selects them by ID. When the notebook's runtime reports a `marimo_version`,
`MarimoAdapter` binds and reads named values through `runtime.execute`. marimo's
widget inputs and the `public/` and `@file/` files that outputs reference
come from marimo's editor server, which serves them beside an API URL that
ends in `/api/marimo/v1`. On another host they raise
`HostError("unsupported-operation")` with the missing part in the message.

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

A private copy links `__marimo__/cache` to the author folder's cache and mirrors
`PYTHONPYCACHEPREFIX` when set. On a read-only folder it uses a temporary cache.
Pass `--no-share-cache` or `share_cache=False` to isolate the cache on a
writable folder.

Two marimo 0.26.0 caveats:

- **Matplotlib figures**: cached matplotlib figures can break cleanup in later
  cells. Pass `--no-cache-cells` for affected notebooks.
- **Console output**: cells restored from cache can have empty console output.
  Disable caching if printed text is part of your recording.

## Adapters and driver slots

Changing inputs and reading values go beyond core Host Protocol v1. An
**adapter** (`HostAdapter`) binds a **driver** to each of four slots on
`HostDrivers`:

| Slot        | Driver protocol        | Responsibility                                                    |
| ----------- | ---------------------- | ----------------------------------------------------------------- |
| `inputs`    | `InputDriver`          | Discover controls, read current values, and write frontend values |
| `overrides` | `SourceOverrideDriver` | Rewrite defining cell source for ordinary inputs                  |
| `values`    | `ValueReader`          | Validate read requests and read revision-stamped values and media |
| `resources` | `ResourceReader`       | Find and fetch local files referenced by cell outputs and reads   |

Each slot resolves on its own: explicit `drivers` first, then registered
adapters from highest `priority` down, then the built-in `MarimoAdapter`
(priority `0`), which binds only on marimo hosts.

A `ClosedDriver` keeps a slot closed, so no adapter of lower priority fills it.
`DeniedDriver(operation)` raises `forbidden` (403) when the notebook withholds an
operation the host offers. `UnsupportedDriver(operation)` raises
`unsupported-operation` (501) when the host lacks the capability. See
[Host client and adapters](../reference/python/host-client#capability-adapters-and-drivers)
to register an adapter. The adapter interface lives in
`marimo_export.host.experimental` and can change in any minor release.

Next: [Verification and trust](./integrity-and-trust).
