---
title: "Cell output and named reads"
description: "Choose between capturing displayed cell results and reading typed notebook values."
---

# Cell output and named reads

A **cell output** is the result the notebook displays. Its console holds text
and media written while that cell ran. A **named read** requests a variable or
part of one in a particular representation. A variable can be readable even
when its cell displays something else.

| Consumer                      | Recording plan                                        | Result                                                                       |
| ----------------------------- | ----------------------------------------------------- | ---------------------------------------------------------------------------- |
| Book showing a notebook       | Keep the default `outputs: all` and omit `reads`      | The notebook snapshot contains the cells' retained outputs and console items |
| Report showing selected cells | List the cell IDs in `outputs`                        | The snapshot retains notebook structure and those cells' display items       |
| Chart application             | Use `outputs: []` and request the table under `reads` | Each state has a named read with a media reference                           |

The [market example](../guide/market-dashboard) reads a table as an
[Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format),
a binary format for columnar data. It also requests a chart as PNG. Each
read records the variable revision, actual media type, digest, and byte
length. A consumer can fetch the chart independently of the table.

A concrete media type asks for data. `application/json` converts the value,
including Pydantic models, dataclasses, dates, and tables, through data
rules, so a type's own display stays out of the data. `*/*`, or an empty list
of accepted types, asks for the display form marimo would show. A
[read specification](../reference/recording-plan#named-reads) defines that
choice per read.

A read can also name a **transform**, Python source that turns the selected
value into the value to represent, such as `lambda orders: orders[-5:]`.
**Rules** say how types become plain data or bytes. A rules file adds
`rules.data("shop.models:Owner", ...)` for a type the
[default rules](../reference/python/values#json-data) leave out. A value with
no representation in the accepted types answers `not-acceptable` (406),
naming the item's path and the accept entry, rule, or transform that answers
the read. A recording can keep that answer as the state's read problem. A
transform or rule that raises or changes between runs fails the recording.
