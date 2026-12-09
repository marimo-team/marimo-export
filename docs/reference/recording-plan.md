---
title: "Recording plan"
description: "Define states, cell output selection, named reads, and byte budgets in JSON or YAML."
---

# Recording plan

Pass a plan file to `marimo-export record --plan FILE` or
`RecordingPlan.from_file(path)`. A plan is a JSON or YAML object. This one
captures the number of days at two positions of the quickstart's slider.

```yaml
default_state: weekly
states:
  weekly: {}
  monthly: { days: 30 }
outputs: []
widgets: false
reads:
  days: { variable: summary, pointer: /days, accept: [application/json] }
```

The monthly state's read named `days` points to the JSON representation of
`30`. Fields outside the declared plan or read shape cause a plan error.

| Field           | Meaning                                                                        | Default                                                            |
| --------------- | ------------------------------------------------------------------------------ | ------------------------------------------------------------------ |
| `default_state` | Name of the state to open by default. Required when declaring rows or a matrix | Current state named `default` for an empty state space declaration |
| `states`        | Map of state names to sparse input assignments                                 | Empty                                                              |
| `matrix`        | Map of input names to arrays of values for a Cartesian product                 | Empty                                                              |
| `ordinary`      | Variable names to override by editing their defining cells on the owned copy   | Empty                                                              |
| `outputs`       | Authored cell IDs whose output and console are recorded, or `all`              | `all`                                                              |
| `reads`         | Map of application-chosen names to read requests                               | Empty                                                              |
| `widgets`       | `true` requires widget state, `false` omits the widget snapshot                | Record widget state when available                                 |
| `include_code`  | Keep visible authored source in recorded cell records                          | `false`                                                            |
| `limits`        | Byte budgets `manifest_bytes`, `member_bytes`, and `total_bytes`               | [Reader defaults](recording#large-recordings)                      |

## Named states and matrices

Named rows and matrix rows share a baseline. Missing values in a row take
the value observed in the notebook before the recorder applies that row.
Matrix aliases use `matrix-000000`, `matrix-000001`, and subsequent indices.
Two rows that resolve to the same complete input vector share a recorded
state and retain their aliases. The default must select an existing alias.

Input values use [portable JSON](portable-json). Widget inputs take their
frontend representation, such as a list for a dropdown. Use `inspect` to
discover live control domains. A variable in `ordinary` identifies a
Python input by its bound name. The recorder finds its defining cell in
the host snapshot and checks the cell etag before changing the private copy.

## Named reads

| Field      | Contract                                                                                                                            |
| ---------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| `variable` | Required notebook variable name                                                                                                     |
| `pointer`  | Optional [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901), such as `/metrics/0`. Omitted or empty selects the variable itself |
| `accept`   | Ordered list of media types. Omitted or empty requests native rendering                                                             |
| `size`     | Optional requested drawing size in points with `width` or `height`                                                                  |

For a JSON read, request `application/json`. A native rendering is the
representation marimo would display for the value. Store separate read names
when the same variable is needed in more than one representation, such as
an image for a page and Arrow for a table consumer.

## Cell selection

`outputs: []` keeps the structure and named reads and skips displayed
output and console items. An explicit list selects those items by their
owning execution's cell ID. Use `marimo-export inspect NOTEBOOK --json` to
find the IDs. A selected cell can have an empty display. [Notebook recordings](recording)
describes how readers interpret these snapshots.
