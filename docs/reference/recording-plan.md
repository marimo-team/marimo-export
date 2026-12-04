---
title: "Recording plan"
description: "JSON and YAML schema and defaults for recording plans: states, matrices, ordinary inputs, cell selection, named reads, rules, and byte limits."
---

# Recording plan

Schema and defaults for JSON or YAML plan files passed to
`marimo-export record --plan FILE` or `RecordingPlan.from_file(path)`.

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

Unknown fields in the plan object or any read entry raise `SpecError`.

## Plan fields

| Field           | Type                  | Meaning                                                                                                                                                          | Default                                                                                  |
| --------------- | --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `default_state` | `string`              | Alias opened by default. Required whenever `default_state`, `states`, or `matrix` appears in the file, and must match an alias produced by `states` or `matrix`. | `default` (current state) when none of `default_state`, `states`, or `matrix` is present |
| `states`        | `object`              | Map of state aliases to sparse input assignments (state rows).                                                                                                   | `{}`                                                                                     |
| `matrix`        | `object`              | Map of input names to nonempty arrays of distinct portable JSON values for a Cartesian product.                                                                  | `{}`                                                                                     |
| `ordinary`      | `string[]`            | Distinct variable names overridden by editing defining cells on an owned private notebook copy.                                                                  | `[]`                                                                                     |
| `outputs`       | `"all"` or `string[]` | Authored cell IDs whose cell output and console are recorded, or `"all"`.                                                                                        | `"all"`                                                                                  |
| `reads`         | `object`              | Map of nonempty read names to named read objects.                                                                                                                | `{}`                                                                                     |
| `rules`         | `string[]`            | Paths to Python [`Rules`](python/values#rules) files applied to every read, resolved relative to the plan's folder. A later file wins for the same type.         | `[]`                                                                                     |
| `widgets`       | `boolean` or `null`   | `true` requires a widget snapshot, `false` omits it.                                                                                                             | `null` (record when an `InputDriver` binds)                                              |
| `include_code`  | `boolean`             | Keep visible authored cell source in recorded cell records.                                                                                                      | `false`                                                                                  |
| `limits`        | `object`              | Nonnegative safe integer byte budgets: `manifest_bytes`, `member_bytes`, `total_bytes`.                                                                          | [Reader defaults](recording#read-larger-recordings)                                      |

## Named states and matrices

Rows in `states` and Cartesian combinations in `matrix` share one **baseline**
(the starting values observed before any row runs). Omitted inputs in a state
row inherit the baseline. Matrix rows receive sequential aliases `matrix-000000`,
`matrix-000001`, and so on. Rows resolving to the same complete input vector
share one state and keep all their aliases.

Input names must be nonempty strings of at most 255 UTF-8 bytes. The bound
driver validates language rules, so a marimo ordinary input must be a valid
non-keyword Python identifier. Input values must belong to
[portable JSON](portable-json). Controls take frontend values (check
`marimo-export inspect NOTEBOOK --json` for live domains).

## Named reads

Each entry in `reads` maps a nonempty read name to an object:

| Field       | Type       | Contract                                                                                                                                       | Default    |
| ----------- | ---------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | ---------- |
| `variable`  | `string`   | Required bound notebook variable name.                                                                                                         | (required) |
| `pointer`   | `string`   | [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) (such as `/metrics/0`), up to 64 tokens and 4,096 bytes. Empty selects the whole value. | `""`       |
| `transform` | `string`   | `file.py:function` (resolved relative to the plan's folder) or a Python expression evaluating to a callable, run after `pointer`.              | `null`     |
| `accept`    | `string[]` | Ordered media types (up to 32 unique entries). Omitted, empty, or `*/*` requests display form.                                                 | `[]`       |
| `size`      | `object`   | Drawing size in points (1/72 inch), such as `{ width: 251.3 }` or `{ height: 113.4 }` (each between `1` and `3600`).                           | `null`     |

```yaml
rules: [rules.py]
reads:
  latest: { variable: orders, transform: "views.py:latest", accept: [application/json] }
  count: { variable: orders, transform: "lambda orders: len(orders)", accept: [application/json] }
  table: { variable: orders, accept: [application/vnd.apache.arrow.stream] }
  chart: { variable: figure, accept: [image/svg+xml, image/png], size: { width: 251.3 } }
```

Concrete media types request data under `rules` and `DEFAULT_RULES`, ignoring
display methods. Omitting `accept`, passing `[]`, or including `*/*` requests
display form. Use separate read names to store one variable in multiple formats.

Transforms and rules receive live objects and must be deterministic without
mutating inputs. Two runs producing different bytes fail with `nondeterministic`
(409), and a raising transform or rule fails with `read-failed` (500). Before
changing any input, the recorder checks every read and rules file via the bound
value reader's [`check()`](python/host-client#capability-adapters-and-drivers)
and aborts without touching inputs if any check fails.

## Cell selection

- `outputs: all` (default): keeps cell output and console for every authored
  cell.
- `outputs: ["Hbol", "MJUe"]`: keeps cell output and console only for executions
  owned by the listed cell IDs (from `marimo-export inspect NOTEBOOK --json`).
  Structural records remain for all cells.
- `outputs: []`: keeps structural records and named reads while omitting all
  cell output and console items.

See [Recording format](recording) for replay and validation rules.
