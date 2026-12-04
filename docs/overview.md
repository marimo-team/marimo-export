---
title: "What is marimo-export?"
description: "See how marimo-export records chosen states of a marimo notebook into static files for Python and browser applications."
---

# What is marimo-export?

marimo-export runs a [marimo](https://marimo.io/) reactive Python notebook over
selected input values and writes a self-contained **recording** of the results.
Python programs and browser applications open that recording directly from
static files after the host shuts down.

The [quickstart](guide/getting-started) records a report with a `days` slider at
two positions. Switch between **Weekly** and **Monthly** below to see the app
load each state's verified bytes without starting Python.

<StaticApp example="quickstart" />

| Alias     | Input vector   | Named read `summary`                 |
| --------- | -------------- | ------------------------------------ |
| `weekly`  | `{"days": 7}`  | `{"days":7,"label":"Last 7 days"}`   |
| `monthly` | `{"days": 30}` | `{"days":30,"label":"Last 30 days"}` |

## How a recording works

Each [state](concepts/states-and-inputs) stores the notebook results for one
complete **input vector** assigning a value to every recorded input. You can
declare individual state rows by alias or expand a Cartesian matrix, and the
recorder deduplicates identical input vectors automatically.

Inside each state, the **notebook snapshot** holds the cell structure, execution
outcomes, and selected cell outputs and console items. A
[named read](concepts/outputs-and-representations) independently extracts any
notebook variable, or a nested part of it, in a requested media type such as
JSON, Apache Arrow, SVG, PNG, or the notebook's display form.

A [recording](concepts/recordings) pairs one **manifest** (`recording.json`)
with content-addressed **state documents** (`states/<sha256>.json`) and **media**
files (`media/<sha256>`). Naming files by their
[SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) cryptographic digest
deduplicates identical bytes across states and lets readers detect tampered or
incomplete files. During capture, marimo-export connects to an owned or borrowed
[host](concepts/hosts-and-adapters) through marimo's host protocol.
[How marimo-export works](how-it-works) follows one recording of the quickstart
through each request, record, and file.

## Packages

| Package                      | Environment               | Role                                                                                                |
| ---------------------------- | ------------------------- | --------------------------------------------------------------------------------------------------- |
| `marimo-export`              | Python (PyPI)             | CLI (`record`, `inspect`, `read`, `hosts`, `capture`, `verify`), host client, recorder, and reader. |
| `@marimo-team/marimo-export` | Browser and Node.js (npm) | Zero-dependency recording reader, portable JSON helpers, and runtime read program.                  |

Continue with [When to use marimo-export](why) or build your first recording in
[Get started](guide/getting-started).
