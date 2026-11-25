---
title: "Market dashboard"
description: "Explore a recorded market notebook through an interactive browser application."
---

# Market dashboard

The dashboard records a [marimo](https://marimo.io/) notebook at five named
combinations of stock symbols and reporting interval. Compare the notebook
with the application.

<StaticApp />

The notebook computes the selected prices, market summary, and performance
chart. The plan makes these values available to the page.

| Read                   | Representation                                                                                     |
| ---------------------- | -------------------------------------------------------------------------------------------------- |
| `market_summary`       | JSON summary                                                                                       |
| `price_history`        | [Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format) |
| `performance_chart`    | [Vega-Lite](https://vega.github.io/vega-lite/) chart specification as JSON                         |
| `performance_snapshot` | PNG image                                                                                          |

A change of state selects the recorded bytes for all four reads. The
`symbols_selector` control takes frontend selections, and `interval` is an
ordinary input. The page owns the controls and rendering. The notebook's
financial data is captured when the recording runs.

## Run the project

From a checkout of marimo-export, install the workspace and run the example.
The recording needs network access to retrieve historical prices from
[Yahoo Finance](https://finance.yahoo.com/).

```bash
make bootstrap
cd examples/vite-vanilla
pnpm run record
pnpm run dev
```

Open the local URL printed by [Vite](https://vite.dev/), the development
server. The example's [notebook](https://github.com/marimo-team/marimo-export/blob/main/examples/vite-vanilla/finance.py),
[recording plan](https://github.com/marimo-team/marimo-export/blob/main/examples/vite-vanilla/finance.plan.yaml),
and [page code](https://github.com/marimo-team/marimo-export/blob/main/examples/vite-vanilla/src/main.ts)
show what belongs in the computation, the recording, and the application.
