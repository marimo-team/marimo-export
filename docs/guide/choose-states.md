---
title: "Choose states and matrices"
description: "Declare state rows, Cartesian matrices, controls, ordinary inputs, and cell outputs in a recording plan."
---

# Choose states and matrices

Declare named state rows, Cartesian matrices, controls, ordinary inputs, and
selected cell outputs in a YAML or JSON recording plan.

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

This plan produces three states: `{"days": 7}` (carrying the alias `weekly`
alongside its matrix alias), `{"days": 14}`, and `{"days": 30}`. Identical
input vectors are recorded once and preserve every alias pointing to them.

Inspect a notebook to discover its cell IDs, variable names, and control
domains before writing a recording plan:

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

## Control inputs and ordinary inputs

A **control** accepts its frontend value. For example, a checkbox accepts a
boolean (`true` or `false`), and a single-select dropdown can expect a list
holding the selected option (`["weekly"]`). Check each control's `domain` and
`initial` value in `inspect --json` before writing state rows.

To vary an **ordinary input** (a plain Python variable rather than a marimo UI
control), list its name under `ordinary` and assign its values in `states` or
`matrix`:

```yaml
default_state: daily
ordinary: [interval]
states:
  daily: {}
  weekly:
    interval: 1wk
```

Ordinary inputs edit the variable's defining cell on an owned private notebook
copy. Use `marimo-export record` for plans with `ordinary` entries. A borrowed
host (`marimo-export capture`) supports granted controls only.

For how baselines, deduplication, and input types work, see
[States and inputs](../concepts/states-and-inputs). For programmatic discovery
of finite control domains, see
[Recorder: Selecting inputs](../reference/recorder#selecting-inputs).

## Select cell outputs

Use `outputs` to choose which authored cells keep their cell output and console
items in each state's notebook snapshot:

- `outputs: all` (default) captures every cell's output and console.
- `outputs: [vblA, bkHC]` captures only the listed cell IDs reported by `inspect`.
- `outputs: []` omits all cell outputs and console items while keeping the
  notebook snapshot structure and all named reads.

The recorder copies local file references found in selected cell outputs into
the recording's verified media.

To select nested values, apply transforms, or request specific media types for
named reads, continue to
[Read values with transforms and rules](read-values). For every plan field and
default, see the [recording plan reference](../reference/recording-plan).
