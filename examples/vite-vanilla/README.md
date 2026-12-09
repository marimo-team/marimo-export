# Market dashboard with vanilla Vite

This dashboard compares five technology stocks across five recorded watchlists.
The notebook fetches a month of prices from
[Yahoo Finance](https://finance.yahoo.com/), computes returns, and builds the
performance chart. The browser app reads the market summary and
[Vega-Lite](https://vega.github.io/vega-lite/) declarative chart specification
as JSON, the price history as an
[Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format)
(a binary columnar table format), and the chart image as PNG.

[Open the published dashboard](https://marimo-team.github.io/marimo-export/examples/market-dashboard/application/).

## Record and serve the dashboard

From the repository root:

```bash
pnpm install
uv sync
cd examples/vite-vanilla
pnpm run record
pnpm run verify:recording
pnpm run dev
```

Recording needs network access to Yahoo Finance. The notebook environment
includes Polars and Altair for analysis and `vl-convert-python` to render PNG
images.

Open the URL printed by [Vite](https://vite.dev/) and choose **Weekly**. The
watchlist displays all five companies with weekly close changes, the ticker
selector focuses the quote detail chart inside that state, and the page URL
stores the selected alias as `?view=weekly_view`.

## Notebook and application

[finance.plan.yaml](finance.plan.yaml) declares five state aliases and four
named reads. The `weekly_view` state overrides the `interval` ordinary input on
an owned private copy of the notebook, while the other watchlists set the
`symbols_selector` control. [finance.py](finance.py) defines the summary, price
table, and chart, and [market_summary.py](market_summary.py) calculates period
metrics.

[src/main.ts](src/main.ts) opens `public/recording/` by state alias, decodes
the Arrow IPC stream with [Flechette](https://github.com/uwdata/flechette), and
renders the Vega-Lite chart with
[Vega-Embed](https://vega.github.io/vega-embed/). The static app and the
notebook's [anywidget](https://anywidget.dev/) (a custom interactive widget
framework) share the same [quote chart](src/quote-detail.js).
