# Market dashboard with vanilla Vite

The dashboard compares technology stocks over five recorded market views.
The notebook retrieves a month of prices from [Yahoo Finance](https://finance.yahoo.com/),
calculates returns, and draws the chart. The browser reads the resulting
market summary and chart specification as JSON, the underlying prices as an
[Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format),
and the chart image as PNG.

[Open the published dashboard](https://marimo-team.github.io/marimo-export/examples/market-dashboard/application/).

## Record and serve the dashboard

From the repository root:

```bash
make bootstrap
cd examples/vite-vanilla
pnpm run record
pnpm run verify:recording
pnpm dev
```

Recording requires network access to Yahoo Finance. The notebook environment
contains Polars and Altair for analysis and `vl-convert-python` to draw PNGs.

Choose **Weekly** in the app. The watchlist shows all five companies and the
change column compares weekly closes. The ticker selector focuses the quote
detail chart within that view. The page URL preserves the saved view alias
in `?view=weekly_view`.

## Notebook and application

[finance.plan.yaml](finance.plan.yaml) declares the watchlists and four named
reads. The weekly state overrides the ordinary Python variable `interval`
on a private notebook copy. The other watchlists change the
`symbols_selector` control. [finance.py](finance.py) exposes the summary,
price table, and chart. [market_summary.py](market_summary.py) calculates
the period metrics.

[src/main.ts](src/main.ts) reads `public/recording/` by state alias, decodes
the Arrow table using [Flechette](https://github.com/uwdata/flechette),
and displays the Vega-Lite chart using [Vega Embed](https://vega.github.io/vega-embed/).
The application and the notebook's [AnyWidget](https://anywidget.dev/)
share the [quote chart](src/quote-detail.js).
