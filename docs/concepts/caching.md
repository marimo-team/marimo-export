---
title: "Notebook computation cache"
description: "Configure native marimo cell caching for privately hosted recordings."
---

# Notebook computation cache

marimo runs the notebook and owns its [cell cache](https://docs.marimo.io/api/caching/).
When enabled, the host can restore eligible computed values during recording.
The recorder obtains the current results through the host protocol and writes
the representations requested by the plan. For example, an Arrow read
contains a stream of table values, and its digest identifies the bytes the
reader will receive.

## Choose a cache policy

The owned host uses the notebook environment's marimo configuration. With
marimo 0.26.0, automatic cell caching is off by default. To enable it for a
single run, use the CLI flag.

```bash
uv run marimo-export record report.py --cache-cells --plan report.plan.yaml --output dist/report
```

Declare `[tool.marimo.runtime]` with `cache_cells = true` in the notebook's
[inline script metadata](https://peps.python.org/pep-0723/) to make that
choice part of the notebook. `--no-cache-cells` overrides it for one run.
On marimo 0.26.0, restoring a cached matplotlib figure can leave subsequent
cells unable to clean up their figures. Use `--no-cache-cells` for an
affected notebook.
A restored cell can also have an empty console. Record a fresh execution
when console text is part of the material you publish.

## Reuse across recordings

`open_host()` runs the notebook in a private copy of its folder. The copy's
`__marimo__/cache` links to the corresponding directory in the author’s
folder, so fresh hosts can use the same native computation cache.
When `PYTHONPYCACHEPREFIX` is set, the copy links to the author's mirrored
cache under that prefix.

When the author's folder refuses the cache directory, as a read-only
checkout does, the copy keeps a private cache that the host removes on
exit. Computations then stay with that launch. Pass `--no-share-cache` or
`share_cache=False` to choose a private cache for a writable folder.

A recording remains readable after the host exits or the computation cache
is cleared. Keep the complete recording directory to retain its states.
