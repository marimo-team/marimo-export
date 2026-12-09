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

An empty list of accepted types requests marimo's native rendering of a
variable. To consume JSON with a JSON parser, request `application/json`
explicitly. A [read specification](../reference/recording-plan#named-reads)
defines that choice per read.
