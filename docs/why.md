---
title: "When to use marimo-export"
description: "Choose the runtime that can deliver your notebook interactions."
---

# When to use marimo-export

Use a recording when readers can choose among results you can enumerate in
advance. A book can publish one state with all displayed cells. A dashboard
can record several regions, read a table for each region, and render charts
from the corresponding files.

| Interaction                                          | Where computation happens                                                                | What readers receive                      |
| ---------------------------------------------------- | ---------------------------------------------------------------------------------------- | ----------------------------------------- |
| Choose a recorded state                              | marimo runs the selected inputs before publication                                       | A manifest, state documents and media     |
| Submit arbitrary new inputs                          | A live [marimo](https://marimo.io/) host executes reactive cells                         | Results from a running Python environment |
| Execute a compatible notebook locally in the browser | A [WebAssembly](https://webassembly.org/) runtime executes Python on the reader's device | Notebook code, runtime, and dependencies  |

A recording can serve a report whose analysis needs native Python libraries or
access to private data during production. Review the results you publish:
values, console entries, images, or widget state can contain private data.
[Verification and trust](concepts/integrity-and-trust) describes which files
a reader checks and where applications grant rendering authority.

The number of distinct input vectors determines how many states the recorder
captures. If a slider accepts thousands of values, choose a few meaningful
positions or keep a live host available for exploratory work.
