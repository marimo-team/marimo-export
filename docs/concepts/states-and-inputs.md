---
title: "States and inputs"
description: "Understand baselines, aliases, complete input vectors, controls, and ordinary inputs in a recording."
---

# States and inputs

Select recorded notebook results predictably by **alias** or by complete **input vector**. Two rows that resolve to the same complete input vector share one **state** and keep every alias attached to it.

```yaml
default_state: weekly
states:
  weekly: {}
  monthly: { days: 30 }
matrix:
  days: [7, 14, 30]
```

With a notebook whose `days` slider starts at `7`, this plan produces three states instead of five:

| State | Aliases                    | Complete input vector |
| ----- | -------------------------- | --------------------- |
| 1     | `weekly`, `matrix-000000`  | `{"days": 7}`         |
| 2     | `matrix-000001`            | `{"days": 14}`        |
| 3     | `monthly`, `matrix-000002` | `{"days": 30}`        |

## Baselines, state rows, and aliases

A **state** holds the captured notebook snapshot, named reads, files, and extensions for one complete **input vector** (a [portable JSON](../reference/portable-json) object assigning one value to every **input** declared in the manifest).

The **baseline** is the set of input values observed in the notebook before the recorder applies any **state row**. A named state row can leave inputs out. The recorder fills missing inputs from the baseline, even after an earlier row changed them. A `matrix` takes the Cartesian product of its declared input domains and names its rows `matrix-000000`, `matrix-000001`, and so on.

Each **alias** is a human-readable string that resolves to one state in the manifest. The manifest also names a default alias that readers open when no selection is given. Requesting an input vector outside the manifest raises a not-found error and requires either a new recording or a live host.

## Controls and ordinary inputs

Every input in a recording is either a **control** or an **ordinary input**:

| Input kind         | How the recorder changes it                                                    | Works on a borrowed host?                | Declared in `ordinary`? |
| ------------------ | ------------------------------------------------------------------------------ | ---------------------------------------- | ----------------------- |
| **control**        | Writes the marimo UI element's frontend value through an `InputDriver`         | Yes, when the host permits editor access | No                      |
| **ordinary input** | Rewrites the Python variable's defining cell on an owned private notebook copy | No (requires an owned copy)              | Yes                     |

A **control** (such as a slider, checkbox, switch, number, radio, or dropdown) uses the value marimo's frontend sends, such as an integer for a slider or a list of selected labels for a dropdown. An **ordinary input** overrides any top-level Python variable whose value fits in portable JSON by rewriting its defining cell and rerunning dependent cells.

Next: write a plan in [Choose states and matrices](../guide/choose-states) or check the schema in [Recording plan](../reference/recording-plan).
