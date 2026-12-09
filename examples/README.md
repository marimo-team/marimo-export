# Notebook recording examples

- [Report windows](quickstart/README.md) records two `days` control states,
  captures a `report` named read in display form and a `summary` named read as
  JSON, and opens the recording in Python or the browser.
- [Market dashboard](vite-vanilla/README.md) records five stock watchlists
  combining a `symbols_selector` control and an `interval` ordinary input. Its
  Vite app decodes an Arrow IPC stream of prices, renders a Vega-Lite chart and
  PNG snapshot, and lets readers inspect each ticker inside the selected state.
