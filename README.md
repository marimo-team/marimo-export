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
  <a href="docs/guide/getting-started.md"><strong>Getting started</strong></a> ·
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

marimo-export records selected states of a [marimo](https://marimo.io/)
reactive Python notebook. A **recording** contains the notebook's cell results,
the values you choose to read, and the media bytes they reference. Python
programs and browser applications can select any recorded state after the
notebook shuts down.

[Try the notebook and dashboard](https://marimo-team.github.io/marimo-export/guide/market-dashboard).

## Record a notebook

Install the CLI with [uv](https://docs.astral.sh/uv/) and make the notebook's
`marimo` executable available on `PATH`. For the bundled quickstart, install both
packages in the same environment and run these commands in
[examples/quickstart](examples/quickstart).

```bash
uv add marimo-export marimo
mkdir -p dist
uv run marimo-export record report.py --plan report.plan.yaml --output dist/report
uv run marimo-export verify dist/report
```

The plan captures a seven-day and a thirty-day report. Recording executes the
notebook with the host process's permissions. Reading the resulting files
requires only `marimo-export` in Python or `@marimo-team/marimo-export` in a
browser application.

```python
import json

from marimo_export.recording import open_recording

report = open_recording("dist/report")
monthly = report.state("monthly")
print(json.loads(report.media(monthly.reads["summary"].media)))
# {'days': 30, 'label': 'Last 30 days'}
```

## Documentation

- [Get started](docs/guide/getting-started.md) with a complete notebook and recording plan.
- [Choose states and reads](docs/guide/choose-states.md) or [record through a running host](docs/reference/recorder.md).
- [Use a recording in a browser](docs/guide/browser-applications.md) and [serve the files](docs/guide/deploy.md).
- [Look up CLI commands](docs/reference/cli.md), [Python operations](docs/reference/python-api.md), and the [recording format](protocols/recording/README.md).

[Contributing](CONTRIBUTING.md) · [Architecture](development_docs/architecture.md) ·
[Security](SECURITY.md) · [Apache-2.0](LICENSE)
