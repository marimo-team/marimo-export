---
title: "States and inputs"
description: "Understand baselines, aliases, and complete input vectors in a recording."
---

# States and inputs

A **state** assigns one value to each input the recording varies. A report
might name the vector `{"days": 7}` as `weekly`. After opening the recording,
a reader can select the state by that name or by its complete input vector.

The **baseline** is the state of the notebook when recording begins. A named
row can leave values unspecified. The recorder fills them from that baseline,
including when the preceding row used different values. A matrix takes one
value from each declared input domain to form complete rows. Multiple names
for the same completed vector become aliases of one recorded state.

A **control input** takes the value marimo's frontend sends, such as an integer
for a slider. An **ordinary input** is a named Python variable the recorder
overrides by editing its defining cell on the private notebook copy. Give
ordinary inputs explicitly in the [recording plan](../reference/recording-plan).

The manifest names a default alias. Selecting it reads the previously
recorded files. Choosing an input vector outside the manifest requires
another recording or a live notebook.
