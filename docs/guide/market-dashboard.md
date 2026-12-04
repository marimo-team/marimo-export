---
title: "Market dashboard"
description: "Explore a five-state stock dashboard combining controls, ordinary inputs, JSON, Arrow, Vega-Lite, and PNG."
---

# Market dashboard

This example records a [marimo](https://marimo.io/) financial notebook across
five watchlists combining a `symbols_selector` control and an `interval`
ordinary input, exposing four named reads in three media types. Compare the
authored notebook with the static browser app below.

<StaticApp />

The recording plan captures the summary metrics, underlying price table,
interactive chart specification, and static chart snapshot for each watchlist:

| Named read             | Media type                            | Content                                                                                                                                                |
| ---------------------- | ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `market_summary`       | `application/json`                    | Structured return and leader metrics                                                                                                                   |
| `price_history`        | `application/vnd.apache.arrow.stream` | Price table encoded as an [Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format), a binary columnar format |
| `performance_chart`    | `application/json`                    | [Vega-Lite](https://vega.github.io/vega-lite/) declarative chart specification                                                                         |
| `performance_snapshot` | `image/png`                           | Rendered chart PNG image                                                                                                                               |

Switching watchlists loads all four verified reads for that state. The
`symbols_selector` control takes a list of ticker symbols, and `interval` is an
ordinary input overridden on a private copy for the `weekly_view` state. All
historical prices are fetched during recording.

## Run the project

From a checkout of marimo-export, install the workspace, record and verify the
notebook, and start the development server. Recording requires network access
to retrieve historical prices from [Yahoo Finance](https://finance.yahoo.com/).

```bash
pnpm install
uv sync
cd examples/vite-vanilla
pnpm run record
pnpm run verify:recording
pnpm run dev
```

Open the local URL printed by [Vite](https://vite.dev/) and choose **Weekly**.
The watchlist updates to weekly closes and preserves the state alias in the URL
as `?view=weekly_view`.

Read the [notebook](https://github.com/marimo-team/marimo-export/blob/main/examples/vite-vanilla/finance.py),
[recording plan](https://github.com/marimo-team/marimo-export/blob/main/examples/vite-vanilla/finance.plan.yaml),
and [browser app](https://github.com/marimo-team/marimo-export/blob/main/examples/vite-vanilla/src/main.ts)
sources on GitHub.
