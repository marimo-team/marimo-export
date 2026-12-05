---
title: "States and inputs"
description: "How plan rows, the baseline, and matrices resolve to recorded states, and how the recorder changes UI controls and ordinary Python inputs."
---

# States and inputs

A **state** holds the notebook's results for one **input vector**: one value for
every input the plan varies. A plan lists rows, and the recorder writes one
state per distinct input vector.

<StatesFigure />

## Which states does a plan record?

Before it changes anything, the recorder reads the notebook's current input
values. Those values are the **baseline**.

- A **state row** such as `monthly: { days: 30 }` sets inputs by name. An input
  the row leaves out keeps its baseline value, so `weekly: {}` records the
  baseline.
- A `matrix` adds one row for each combination of its lists. Those rows are
  named `matrix-000000`, `matrix-000001`, and so on by position.
- Rows that resolve to the same input vector share one state. Every row name
  stays on that state as an **alias**.

## How does a reader select a state?

Pass an alias, pass a complete input vector, or pass nothing to open the plan's
`default_state`. An input vector that was never recorded raises a not-found
error. Input vectors are [portable JSON](../reference/portable-json) objects.

## How does the recorder change an input?

|                | Control                                                                                                           | Ordinary input                                                |
| -------------- | ----------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- |
| What it is     | A marimo slider, checkbox, switch, number, radio, or dropdown                                                     | A top-level Python variable holding a portable JSON value     |
| In the plan    | Set by name in a row                                                                                              | Listed under `ordinary`, then set by name in a row            |
| The change     | The recorder writes the frontend value: an integer for a slider, a list of labels for a dropdown                  | The recorder rewrites the defining cell and reruns dependents |
| Where it works | An owned host, or a [borrowed host](./hosts-and-adapters#owned-hosts-vs-borrowed-hosts) that grants editor access | An owned host on a private copy of the notebook               |

Next: [Reads and representations](./outputs-and-representations).
