---
title: "Reads and representations"
description: "When to keep cell outputs or named reads, what accept changes about the stored bytes, and how transforms, rules, and read problems fit in."
---

# Reads and representations

A recording can keep **cell output** (what a cell renders, plus its printed
**console**), **named reads** (one variable each, in a format an app can parse),
or both.

```yaml
outputs: []
reads:
  summary: { variable: summary, pointer: /metrics, accept: [application/json] }
  prices: { variable: frame, accept: [application/vnd.apache.arrow.stream] }
  report: { variable: report }
```

## Should I keep cell output or add named reads?

| Goal                        | Plan setting              | What each state keeps                                    |
| --------------------------- | ------------------------- | -------------------------------------------------------- |
| Publish the whole notebook  | `outputs: all`            | Every cell's output and console in the notebook snapshot |
| Publish selected cells      | `outputs: [cell_id, ...]` | Structure plus output and console for listed cells       |
| Power a custom app or chart | `outputs: []` + `reads`   | Independent hash-named media files fetched on demand     |

A named read takes one variable, follows an optional
[JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) into it, runs an optional
transform, and encodes the result in one accepted **media type**. Each read is
its own file, so an app loads only the reads it uses.

## What does `accept` change?

A media type in `accept` asks for data. No `accept` asks for **display form**,
the rendering the notebook itself shows.

<ReadFigure />

- `application/json` goes through data rules. Display methods such as
  `_repr_json_()` stay unused.
- `application/vnd.apache.arrow.stream` stores a table as an
  [Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format).
- `image/svg+xml`, `image/png`, and `application/pdf` render charts and figures.
- `[]` and `*/*` also ask for display form: the **representation** that marimo
  or `represent()` picks (`_mime_()`, IPython `_repr_*_()`, a matplotlib PNG, or
  `text/plain`).

## What can reshape a value before it is stored?

A **transform** is deterministic Python that runs after the JSON Pointer. It
returns a new value and leaves the notebook's object unchanged.

**Rules** convert your own types. A `Rules` file or a `RuleSet` registers
type-to-data converters (`rules.data`) and type-to-media converters
(`rules.media`), checked ahead of `DEFAULT_RULES`.

## What happens when a read fails?

When the value supports none of the accepted types, the read fails with
`not-acceptable` (406) and names the failing path, its type, the available
types, and a fix. The recording stops.

With `record(..., record_read_problems=True)`, three failures that depend on the
value are saved as **read problems** beside the successful reads: missing
pointer target (404), no acceptable format (406), and size budget exceeded
(413). Caller-code and host errors, including `nondeterministic` (409) and
`read-failed` (500), always stop the recording.

Next: [Recordings](./recordings).
