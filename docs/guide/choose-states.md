---
title: "Choose states and cell outputs"
description: "Declare named presets, Cartesian matrices, UI controls, ordinary Python inputs, and cell output selection in a recording plan."
---

# Choose states and cell outputs

Want to record named presets, a grid of input combinations, or only certain
cells? List them in a YAML or JSON **recording plan**. Matching input
combinations are recorded once and keep every alias pointing to them.

```yaml
default_state: weekly
states:
  weekly: { days: 7 }
matrix:
  days: [7, 14, 30]
outputs: []
reads:
  label: { variable: summary, pointer: /label, accept: [application/json] }
```

This plan writes three states: `{"days": 7}` (aliases `weekly` and
`matrix-000000`), `{"days": 14}`, and `{"days": 30}`.

## Inspect a notebook before writing a plan

Run `inspect --json` to list cell IDs, variable names, and UI control domains:

```bash
uv run marimo-export inspect report.py --json
```

```json
{
  "ok": true,
  "result": {
    "notebook_id": "nb-d280v1kms88pbjnw",
    "cells": [
      { "id": "Hbol", "name": "_" },
      { "id": "MJUe", "name": "_" },
      { "id": "vblA", "name": "_" },
      { "id": "bkHC", "name": "_" }
    ],
    "variables": [
      { "id": "...-variable-days", "name": "days", "type": "slider" },
      { "id": "...-variable-summary", "name": "summary", "type": "dict" }
    ],
    "controls": [
      {
        "name": "days",
        "object_id": "MJUe-0",
        "domain": { "kind": "range", "start": 1, "stop": 30, "step": 1 },
        "initial": 7
      }
    ]
  }
}
```

## Override UI controls vs plain Python variables

UI **controls** take frontend values: a checkbox takes `true`/`false`, and a
dropdown can expect a list like `["weekly"]`. Check `domain` and `initial` in
`inspect --json` when unsure.

To vary a plain top-level Python variable (an **ordinary input**), list it under
`ordinary`:

```yaml
default_state: daily
ordinary: [interval]
states:
  daily: {}
  weekly:
    interval: 1wk
```

Ordinary inputs rewrite the variable's defining cell on a private copy of your
folder, so record those plans with `marimo-export record` (`capture` supports UI
controls only). See [States and inputs](../concepts/states-and-inputs) for how
baselines and deduplication work, and
[Recorder: Selecting inputs](../reference/recorder#selecting-inputs) for
programmatic domain discovery.

## Pick which cell outputs to keep

Set `outputs` to choose which cells keep their visual output and printed
console:

- `outputs: all` (default) keeps every cell's output and console.
- `outputs: [vblA, bkHC]` keeps only those cell IDs from `inspect`.
- `outputs: []` drops all cell outputs and console while keeping notebook
  structure and named reads.

Local files referenced by selected outputs join the recording's verified media
automatically.

Next: extract nested data, transforms, and custom types in
[Read values, transforms, and rules](read-values), or check every plan field in
[Recording plan](../reference/recording-plan).
