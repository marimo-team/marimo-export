---
title: "Recording plan"
description: "JSON and YAML schema and defaults for recording plans: states, matrices, ordinary inputs, cell selection, named reads, rules, and byte limits."
---

# Recording plan

Declare states, matrices, ordinary inputs, cell output selection, named reads, rules, and byte budgets in a JSON or YAML file passed to `marimo-export record --plan FILE` or `RecordingPlan.from_file(path)`.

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

With the quickstart notebook, the `monthly` state's `days` read stores the JSON bytes `30`. Any unknown field in the plan object or a read entry raises `SpecError`.

## Plan fields

| Field           | Type                  | Meaning                                                                                                                                                            | Default                                                                                  |
| --------------- | --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------- |
| `default_state` | `string`              | Alias opened by default. Required whenever `default_state`, `states`, or `matrix` appears in the file, and must match an alias produced by `states` or `matrix`.   | `default` (current state) when none of `default_state`, `states`, or `matrix` is present |
| `states`        | `object`              | Map of state aliases to sparse input assignments (state rows).                                                                                                     | `{}`                                                                                     |
| `matrix`        | `object`              | Map of input names to nonempty arrays of distinct portable JSON values for a Cartesian product.                                                                    | `{}`                                                                                     |
| `ordinary`      | `string[]`            | Distinct variable names overridden by editing defining cells on an owned private notebook copy.                                                                    | `[]`                                                                                     |
| `outputs`       | `"all"` or `string[]` | Authored cell IDs whose cell output and console are recorded, or `"all"`.                                                                                          | `"all"`                                                                                  |
| `reads`         | `object`              | Map of nonempty read names to named read objects.                                                                                                                  | `{}`                                                                                     |
| `rules`         | `string[]`            | Paths to Python [`Rules`](python/values#rules) files applied to every read, resolved relative to the recording plan's folder. A later file wins for the same type. | `[]`                                                                                     |
| `widgets`       | `boolean` or `null`   | `true` requires a widget snapshot, `false` omits it.                                                                                                               | `null` (record when an `InputDriver` binds)                                              |
| `include_code`  | `boolean`             | Keep visible authored cell source in recorded cell records.                                                                                                        | `false`                                                                                  |
| `limits`        | `object`              | Nonnegative safe integer byte budgets: `manifest_bytes`, `member_bytes`, `total_bytes`.                                                                            | [Reader defaults](recording#read-larger-recordings)                                      |

## Named states and matrices

State rows in `states` and Cartesian combinations in `matrix` share one **baseline** (the input values observed before any row is applied). Omitted inputs in a sparse state row inherit the baseline. Matrix rows receive sequential aliases `matrix-000000`, `matrix-000001`, and so on. Rows that resolve to the same complete input vector share one state and keep all their aliases.

Input names can be any nonempty string of at most 255 UTF-8 bytes. The bound driver validates language-specific rules, so a marimo ordinary input must be a valid non-keyword Python identifier. Input values must belong to [portable JSON](portable-json). Controls take frontend values (such as a list of selected strings for a dropdown). Run `marimo-export inspect NOTEBOOK --json` to list live control domains.

## Named reads

Each entry in `reads` maps a nonempty read name to an object with these fields:

| Field       | Type       | Contract                                                                                                                                          | Default    |
| ----------- | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------- | ---------- |
| `variable`  | `string`   | Required bound notebook variable name.                                                                                                            | (required) |
| `pointer`   | `string`   | [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) (such as `/metrics/0`), up to 64 tokens and 4,096 bytes. Empty selects the whole variable. | `""`       |
| `transform` | `string`   | `file.py:function` (resolved relative to the recording plan's folder) or a Python expression evaluating to a callable, applied after `pointer`.   | `null`     |
| `accept`    | `string[]` | Ordered media types (up to 32 unique entries). Omitted, empty, or `*/*` requests the display form.                                                | `[]`       |
| `size`      | `object`   | Drawing size in points (1/72 inch), such as `{ width: 251.3 }` or `{ height: 113.4 }` (each between `1` and `3600`).                              | `null`     |

```yaml
rules: [rules.py]
reads:
  latest: { variable: orders, transform: "views.py:latest", accept: [application/json] }
  count: { variable: orders, transform: "lambda orders: len(orders)", accept: [application/json] }
  table: { variable: orders, accept: [application/vnd.apache.arrow.stream] }
  chart: { variable: figure, accept: [image/svg+xml, image/png], size: { width: 251.3 } }
```

A concrete media type requests data under `rules` and `DEFAULT_RULES`, ignoring display methods. Omitting `accept`, passing `[]`, or including `*/*` requests the display form. Declare separate read names to store the same variable in multiple media types.

Transforms and rules receive live notebook values, so they must be deterministic and leave those values unchanged. A read whose two runs give different bytes fails with `nondeterministic` (409), and a transform or rule that raises fails with `read-failed` (500). See [Transform](python/values#transform) and [Rules](python/values#rules). Before changing any input, the recorder validates every read and rules file through the bound value reader's [`check()`](python/host-client#capability-adapters-and-drivers) and aborts without touching notebook inputs if any read is refused.

## Cell selection

- `outputs: all` (default): retains cell output and console for every authored cell.
- `outputs: ["Hbol", "MJUe"]`: retains cell output and console only for executions owned by the listed cell IDs (find IDs with `marimo-export inspect NOTEBOOK --json`). Structural notebook records stay intact.
- `outputs: []`: keeps structural notebook records and named reads while omitting all cell output and console items.

See [Recording format](recording) for how readers validate and replay selected outputs.
