---
title: "States and inputs"
description: "How baselines, aliases, complete input vectors, UI controls, and ordinary Python inputs define recorded states."
---

# States and inputs

How do named presets and matrices turn into recorded states? Every **state**
stores the results for one complete **input vector** (a value for every recorded
input), and rows resolving to the same vector share one state while keeping all
their **aliases**.

```yaml
default_state: weekly
states:
  weekly: {}
  monthly: { days: 30 }
matrix:
  days: [7, 14, 30]
```

With a `days` slider starting at `7`, this plan produces three states:

| State | Aliases                    | Complete input vector |
| ----- | -------------------------- | --------------------- |
| 1     | `weekly`, `matrix-000000`  | `{"days": 7}`         |
| 2     | `matrix-000001`            | `{"days": 14}`        |
| 3     | `monthly`, `matrix-000002` | `{"days": 30}`        |

## Baselines, state rows, and aliases

Before changing anything, the recorder observes the notebook's starting inputs
(the **baseline**). Any input omitted from a sparse **state row** falls back to
that baseline, even after an earlier state moved it. A `matrix` takes the
Cartesian product of its lists and names rows `matrix-000000`, `matrix-000001`,
and so on.

Input vectors are [portable JSON](../reference/portable-json) objects. Readers
select states by alias, by complete input vector, or by omitting selection to
open the manifest's default alias. Requesting an unrecorded input vector raises
a not-found error.

## Controls and ordinary inputs

| Input kind         | How the recorder changes it                                                    | Works on a borrowed host?           | Listed in `ordinary`? |
| ------------------ | ------------------------------------------------------------------------------ | ----------------------------------- | --------------------- |
| **control**        | Writes a marimo UI element's frontend value through an `InputDriver`           | Yes, when editor access is granted  | No                    |
| **ordinary input** | Rewrites the Python variable's defining cell on an owned private notebook copy | No                                  | Yes                   |

Controls (slider, checkbox, switch, number, radio, dropdown) take frontend
values, such as an integer for a slider or a list of labels for a dropdown.
Ordinary inputs override any top-level Python variable whose value fits in
portable JSON and rerun dependent cells.

Next: [Reads and representations](./outputs-and-representations).
