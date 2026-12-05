<p align="center">
  <a href="https://marimo-team.github.io/marimo-export/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="apps/docs/public/brand/marimo-export-lockup-stacked-dark.svg">
      <img alt="marimo-export" src="apps/docs/public/brand/marimo-export-lockup-stacked-light.svg" width="300">
    </picture>
  </a>
</p>

<p align="center">
  <a href="https://marimo-team.github.io/marimo-export/"><strong>Documentation</strong></a> ·
  <a href="docs/guide/getting-started.md"><strong>Get started</strong></a> ·
  <a href="examples/vite-vanilla"><strong>Browser example</strong></a> ·
  <a href="docs/reference/index.md"><strong>Reference</strong></a>
</p>

<p align="center">
  <a href="https://github.com/marimo-team/marimo-export/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/marimo-team/marimo-export/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://pypi.org/project/marimo-export/"><img alt="PyPI" src="https://img.shields.io/pypi/v/marimo-export.svg"></a>
  <a href="https://www.npmjs.com/package/@marimo-team/marimo-export"><img alt="npm" src="https://img.shields.io/npm/v/%40marimo-team%2Fmarimo-export.svg?label=npm"></a>
  <a href="packages/python/pyproject.toml"><img alt="Supported Python versions" src="https://img.shields.io/badge/python-supported-blue.svg"></a>
  <a href="LICENSE"><img alt="Apache License 2.0" src="https://img.shields.io/badge/license-Apache--2.0-6c6f78.svg"></a>
</p>

marimo-export captures chosen states of a [marimo](https://marimo.io/) reactive
Python notebook into a verified **recording** of cell outputs, named reads, and
content-addressed media. Export selected states once so static Python and
browser applications can open them after the host exits, or query one typed
value directly from a live notebook with `marimo-export read`.

[Try the notebook and dashboard](https://marimo-team.github.io/marimo-export/guide/market-dashboard).

## Export a notebook

Install the CLI with [uv](https://docs.astral.sh/uv/) and make `marimo`
available on `PATH`. To run the bundled quickstart, install both packages in the
same environment and run these commands inside
[examples/quickstart](examples/quickstart).

```bash
uv add marimo-export marimo
mkdir -p dist
uv run marimo-export record report.py --plan report.plan.yaml --output dist/report
# Recorded 2 states at .../dist/report (default weekly).
uv run marimo-export verify dist/report
# Verified 2 states at .../dist/report (default weekly).
```

The recording plan captures a seven-day and a thirty-day report. Recording runs
the notebook with the host process's permissions. Reading the published files
requires only `marimo-export` in Python or `@marimo-team/marimo-export` in a
browser application.

```python
from marimo_export import open_recording

report = open_recording("dist/report")
monthly = report.state("monthly")
print(monthly.read("summary").json())
# {'days': 30, 'label': 'Last 30 days'}
```

## Documentation

- [Get started](docs/guide/getting-started.md) with a complete notebook and recording plan.
- [Choose states and matrices](docs/guide/choose-states.md) and [read values with transforms and rules](docs/guide/read-values.md).
- [Use a running notebook](docs/guide/live-notebooks.md) from a terminal or AI agent.
- [Use a recording in a browser app](docs/guide/browser-applications.md) and [automate CI snapshots and deployment](docs/guide/deploy.md).
- [Glossary](docs/concepts/glossary.md), [CLI reference](docs/reference/cli.md), [Python API](docs/reference/python-api.md), and the [recording format](protocols/recording/README.md).

[Contributing](CONTRIBUTING.md) · [Architecture](development_docs/architecture.md) ·
[Security](SECURITY.md) · [Apache-2.0](LICENSE)
