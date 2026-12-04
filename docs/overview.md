---
title: "Overview"
description: "What marimo-export does, when to use a static recording instead of a live server or WebAssembly, and which package to install."
---

# Overview

Want to share charts, tables, or reports from a [marimo](https://marimo.io/)
Python notebook in a website, dashboard, or script without running a Python
server? marimo-export runs your notebook over the input values you choose and
saves the results into a directory of static files called a **recording**.

Try the quickstart below. Clicking **Weekly** or **Monthly** loads verified
static files for `days = 7` and `days = 30` with zero Python behind the page.

<StaticApp example="quickstart" />

## When should I use a recording?

Use a recording when readers pick from input combinations you can list ahead of
time. A publication might record one state with all cell outputs, while a
dashboard records preset filters and stores typed tables and charts for each
one.

| Approach            | Where Python runs                                                                                | What readers download                  | Best fit                                                           |
| ------------------- | ------------------------------------------------------------------------------------------------ | -------------------------------------- | ------------------------------------------------------------------ |
| Static recording    | marimo runs chosen inputs at build time                                                          | Manifest, state documents, media files | Native Python libraries, private data sources, fast static hosting |
| Live marimo host    | A running [marimo](https://marimo.io/) server executes cells on demand                           | Live results from a Python process     | Arbitrary user inputs and open-ended exploration                   |
| Browser WebAssembly | [Pyodide](https://pyodide.org/en/stable/) runs Python in [WebAssembly](https://webassembly.org/) | Notebook code, runtime, and packages   | Small pure-Python notebooks safe to ship directly to every browser |

Build-time execution keeps private database credentials and native packages
(such as Polars, DuckDB, or Matplotlib) off the client. Review what you publish,
because cell outputs, console text, named reads, notebook files, and widget
snapshots all go to readers. See
[Verification and trust](concepts/integrity-and-trust).

Recording time grows with the number of distinct states. For sliders spanning
thousands of positions, pick representative stops in your plan or keep a live
host.

## Which package do I install?

| Package                      | Environment               | Role                                                                                                |
| ---------------------------- | ------------------------- | --------------------------------------------------------------------------------------------------- |
| `marimo-export`              | Python (PyPI)             | CLI (`record`, `inspect`, `read`, `hosts`, `capture`, `verify`), host client, recorder, and reader. |
| `@marimo-team/marimo-export` | Browser and Node.js (npm) | Zero-dependency recording reader, portable JSON helpers, and runtime read program.                  |

Next: record your first notebook in [Get started](guide/getting-started).
