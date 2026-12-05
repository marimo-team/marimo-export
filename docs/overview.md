---
title: "Overview"
description: "Inspect the structure of a recording through a report with two input states."
---

# Overview

A recording stores a finite set of notebook results. The
[quickstart](guide/getting-started) records a report with a slider called
`days`. Select a state to see what changed in the application.

<StaticApp example="quickstart" />

| State     | Inputs         | Named read `summary`                 |
| --------- | -------------- | ------------------------------------ |
| `weekly`  | `{"days": 7}`  | `{"days":7,"label":"Last 7 days"}`   |
| `monthly` | `{"days": 30}` | `{"days":30,"label":"Last 30 days"}` |

A **state** assigns a value to every recorded input. An author can name a
state or declare combinations as a matrix. The **notebook snapshot** stores
cell structure, execution outcomes, and the selected displayed output and console
items. A **named read** captures a variable or a selected part of it in a
requested media type. These reads can include data that the notebook uses
internally and never displays.

The **manifest**, `recording.json`, associates state names and input vectors
with their state documents. Each state document describes its snapshot and
points to the **media** used by its reads, files, and application extensions.
Names in `media/` are SHA-256 digests, so equal bytes can be shared across states.

Python and browser readers open the manifest, fetch a state, and verify
media when they read it. To inspect every referenced file, run
`marimo-export verify DIRECTORY`. Readers can select every state in the
recording. Publish an additional state when a new interaction needs a
different input vector.

[Choose a state space](guide/choose-states) or [inspect the recording format](reference/recording).
