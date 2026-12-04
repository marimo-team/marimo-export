---
title: "Market dashboard"
description: "Explore a five-state stock dashboard combining UI controls, ordinary inputs, JSON, Arrow, Vega-Lite, and PNG."
---

# Market dashboard

What does a multi-format browser app look like in practice? This example records
five watchlists from a [marimo](https://marimo.io/) financial notebook,
combining a `symbols_selector` UI control and an `interval` ordinary input
(overridden on a private copy for `weekly_view`). Switch tabs below to compare
the notebook and the static app.

<StaticApp />

Each watchlist exposes four named reads across three media types:

| Named read             | Media type                            | Content                                                                                                              |
| ---------------------- | ------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| `market_summary`       | `application/json`                    | Structured return and leader metrics                                                                                 |
| `price_history`        | `application/vnd.apache.arrow.stream` | Price table as an [Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format) |
| `performance_chart`    | `application/json`                    | [Vega-Lite](https://vega.github.io/vega-lite/) declarative chart spec                                                |
| `performance_snapshot` | `image/png`                           | Rendered static PNG chart                                                                                            |

## Run the example locally

From a repository checkout, install dependencies, record (fetches historical
prices from [Yahoo Finance](https://finance.yahoo.com/)), verify, and start
[Vite](https://vite.dev/):

```bash
pnpm install
uv sync
cd examples/vite-vanilla
pnpm run record
pnpm run verify:recording
pnpm run dev
```

Choose **Weekly** to load weekly closes and keep the alias in the URL
(`?view=weekly_view`). Browse the sources on GitHub:
[notebook](https://github.com/marimo-team/marimo-export/blob/main/examples/vite-vanilla/finance.py),
[plan](https://github.com/marimo-team/marimo-export/blob/main/examples/vite-vanilla/finance.plan.yaml),
and
[app](https://github.com/marimo-team/marimo-export/blob/main/examples/vite-vanilla/src/main.ts).

Next: automate recording and static hosting in
[Record in CI and deploy](deploy).
