---
title: "Recording plan"
description: "Define states, cell output selection, named reads, transforms, rules, and byte budgets in JSON or YAML."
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
| `rules`         | Python [rules](python/values#rules) files for every read, later files winning  | Empty                                                              |
| `widgets`       | `true` requires widget state, `false` omits the widget snapshot                | Record widget state when available                                 |
| `include_code`  | Keep visible authored source in recorded cell records                          | `false`                                                            |
| `limits`        | Byte budgets `manifest_bytes`, `member_bytes`, and `total_bytes`               | [Reader defaults](recording#read-larger-recordings)                |

## Named states and matrices

Named rows and matrix rows share a baseline. Missing values in a row take
the value observed in the notebook before the recorder applies that row.
Matrix aliases use `matrix-000000`, `matrix-000001`, and subsequent indices.
Two rows that resolve to the same complete input vector share a recorded
state and retain their aliases. The default must select an existing alias.

An input name is the host's name for the input, any nonempty string of at
most 255 UTF-8 bytes. The driver that applies the input checks the name in
its language, so a marimo ordinary input must be a Python variable name
that is not a keyword. Input values use [portable JSON](portable-json).
Widget inputs take their frontend representation, such as a list for a
dropdown. Use `inspect` to discover live control domains. A variable in
`ordinary` identifies a Python input by its bound name. The recorder finds its defining cell in
the host snapshot and checks the cell etag before changing the private copy.

## Named reads

| Field       | Contract                                                                                                                            |
| ----------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| `variable`  | Required notebook variable name                                                                                                     |
| `pointer`   | Optional [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901), such as `/metrics/0`. Omitted or empty selects the variable itself |
| `transform` | Optional `file.py:function`, or a Python expression that evaluates to a callable, applied after `pointer`                           |
| `accept`    | Ordered list of media types. Omitted, empty, or `*/*` requests the display form                                                     |
| `size`      | Optional requested drawing size in points with `width` or `height`                                                                  |

```yaml
rules: [rules.py]
reads:
  latest: { variable: orders, transform: "views.py:latest", accept: [application/json] }
  count: { variable: orders, transform: "lambda orders: len(orders)", accept: [application/json] }
  table: { variable: orders, accept: [application/vnd.apache.arrow.stream] }
```

`rules.py` and `views.py` resolve in the plan file's folder. A read selects
the variable, applies the pointer, then the transform, and represents the
result in the first accepted media type. A concrete media type asks for data
under the [rules](python/values#rules). `application/json` converts the value
with data rules and leaves its display methods unused. `*/*` gives the
representation marimo would display for the value. Store separate read names
when the same variable is needed in more than one representation, such as
an image for a page and Arrow for a table consumer.

A transform and rules receive the notebook's live value and must leave it
unchanged and return the same result for the same value. A transform that
sorts a list in place, for example, changes the notebook variable without a
new revision, and on a borrowed host the author's session keeps that change.
Return a new value, as in `lambda orders: sorted(orders, key=len)`. The
recorder reports `nondeterministic` with the transform's or rules' file when
two runs over one value revision give different bytes, and a transform or
rule that raises fails the recording with `read-failed` naming its file and
line.

Before any input changes, the bound value reader's `check` receives every
read and the plan's rules, and the recorder stops with the inputs unchanged
when the reader refuses one, such as Python on a host whose reader runs no
caller code, or a transform or rules file with a syntax error.

## Cell selection

`outputs: []` keeps the structure and named reads and skips displayed
output and console items. An explicit list selects those items by their
owning execution's cell ID. Use `marimo-export inspect NOTEBOOK --json` to
find the IDs. A selected cell can have an empty display. [Notebook recordings](recording)
describes how readers interpret these snapshots.
