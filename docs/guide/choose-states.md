---
title: "Choose states and reads"
description: "Write a plan for named states, matrices, selected cells, and typed variable reads."
---

# Choose states and reads

Start with the question a reader will ask. If a page switches between a weekly
and a monthly report, record those two positions of the `days` slider. Use a
matrix when every combination of the listed values should be selectable.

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

The vector for seven days appears as both `weekly` and a matrix alias.
The recorder writes that state once. The other two vectors each have their
own state. A read named `label` selects the `label` field of `summary`.
It stays accessible even though the plan omits displayed cell outputs.

Inspect your notebook to find its variable names and cell IDs.

```bash
uv run marimo-export inspect report.py --json
```

Inspection starts the notebook on a private host. Use the reported cell IDs
in `outputs` for a book or report that needs selected displayed cells.
The recorder follows local file references in the retained presentations.

## Choose inputs

A control takes its frontend value. A checkbox accepts a boolean. A
single-select dropdown can send a list holding its selected option. Inspect
the control's domain and current frontend value before declaring rows.

For an ordinary Python variable, add its name to `ordinary` and provide
its values in `states` or `matrix`. The recorder resolves its defining
cell and reruns it with the requested value on an owned private notebook.
A borrowed host can drive granted widget inputs. For programmatic discovery
of finite domains, see [Record notebook states](../reference/recorder#selecting-inputs).

## Choose a representation

List accepted media types in preference order. A page can request
`image/svg+xml` followed by `image/png` for a figure. Inspect the returned
`mimetype` before displaying it. Put rendering libraries in the environment
that executes the notebook. For example, [vl-convert-python](https://pypi.org/project/vl-convert-python/)
renders a Vega-Lite chart as an image.

The [recording plan reference](../reference/recording-plan) defines the fields
and defaults.
