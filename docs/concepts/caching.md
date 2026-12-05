---
title: "Computation cache"
description: "Configure native marimo cell caching for owned hosts and share cached cell results across recordings."
---

# Computation cache

Enable marimo's native [cell cache](https://docs.marimo.io/api/caching/) on an owned host to skip recomputing unchanged cells across recordings.

```bash
uv run marimo-export record report.py --cache-cells --plan report.plan.yaml --output dist/report
```

The command prints `Recorded 2 states at .../dist/report (default weekly).` while reusing any eligible cached cell results. marimo owns the cache and restores computed values inside the host, while the recorder still reads current values through Host Protocol v1 and writes content-addressed representations into the recording.

## Choose a cache policy

An owned host inherits the notebook environment's marimo configuration. On marimo 0.26.0, automatic cell caching is off by default. Override it for one run with `--cache-cells` or `--no-cache-cells` on the CLI, or with `MarimoLauncher(cache_cells=True)` or `MarimoLauncher(cache_cells=False)` in Python.

To opt in per notebook, add `[tool.marimo.runtime]` with `cache_cells = true` to the notebook's [PEP 723 inline script metadata](https://peps.python.org/pep-0723/) (the `# /// script` comment block that embeds tool settings inside a single Python file):

```python
# /// script
# [tool.marimo.runtime]
# cache_cells = true
# ///
```

Two caveats apply on marimo 0.26.0:

- **Matplotlib figures**: Restoring a cached matplotlib figure can leave later cells unable to clean up figures. Pass `--no-cache-cells` or `MarimoLauncher(cache_cells=False)` for affected notebooks.
- **Console output**: A cell restored from cache can have an empty console. Disable cell caching when printed console text is part of what you publish.

## Reuse across recordings

`open_host()` launches on a private copy of the notebook folder. By default, the copy's `__marimo__/cache` links to the corresponding directory in the author's folder so repeated owned launches reuse cached computations. When `PYTHONPYCACHEPREFIX` is set, `open_host()` rehomes that prefix inside the temporary directory and links the copy's mirrored cache to the author's mirrored cache.

When the author's folder refuses the cache directory (such as a read-only checkout), the copy falls back to a private cache that `open_host()` deletes on exit. Pass `--no-share-cache` on the CLI or `share_cache=False` to `open_host()` or `record_notebook()` to force an isolated private cache on a writable folder.

A recording stays readable after the host exits or the cell cache is cleared. Keep the complete recording directory to preserve its states.
