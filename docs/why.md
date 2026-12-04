---
title: "When to use marimo-export"
description: "Choose between a static recording, a live marimo host, and browser WebAssembly."
---

# When to use marimo-export

Use a recording when your audience selects among input states you can enumerate
in advance. A publication can record one state with all cell outputs. A
dashboard can record several presets, extract typed tables and charts for each
state, and serve them as static files.

| Choice              | Where computation happens                                                                                      | What readers receive                 | Best for                                                                |
| ------------------- | -------------------------------------------------------------------------------------------------------------- | ------------------------------------ | ----------------------------------------------------------------------- |
| Static recording    | marimo runs the selected input vectors before publication                                                      | Manifest, state documents, and media | Reports and dashboards needing native Python or build-time private data |
| Live marimo host    | A running [marimo](https://marimo.io/) server executes reactive cells on demand                                | Live results from a Python process   | Arbitrary new inputs and open-ended exploration                         |
| Browser WebAssembly | [Pyodide](https://pyodide.org/en/stable/) runs Python in [WebAssembly](https://webassembly.org/) on the client | Notebook code, runtime, and packages | Lightweight pure-Python notebooks that compute locally in the browser   |

A recording lets build-time computation use native Python libraries or private
databases without shipping either to the browser. Review everything you publish:
cell outputs, console text, named reads, media files, and widget snapshots all
travel to readers. See [Verification and trust](concepts/integrity-and-trust)
for what readers verify and where applications control rendering.

Recording cost scales with the number of distinct input vectors. When a slider
spans thousands of values, pick representative positions in your recording plan
or keep a live host for exploratory work.
