---
title: "Reads and representations"
description: "Choose between capturing cell outputs and reading typed notebook variables with transforms and rules."
---

# Reads and representations

A recording can keep **cell output** (what the notebook displays) alongside **named reads** (variables extracted in a chosen **media type**). A cell can display a Markdown summary while a named read extracts the underlying Python dictionary as JSON or a table as an [Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format) (a binary columnar format for dataframes).

```yaml
outputs: []
reads:
  summary: { variable: summary, pointer: /metrics, accept: [application/json] }
  prices: { variable: frame, accept: [application/vnd.apache.arrow.stream] }
  report: { variable: report }
```

This plan skips cell output and console items, records `summary["metrics"]` as JSON data, records `frame` as an Arrow IPC stream, and records `report` in its **display form**.

## Cell output vs named reads

A **cell output** captures the visual output a cell displays, paired with its **console** (text and media printed while that cell executed). A **named read** selects a bound variable by name, applies an optional [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) (a `/`-delimited path such as `/metrics/0` into a nested structure), applies an optional **transform**, and encodes the result in an accepted media type.

| Consumer                      | Recording plan                        | Result                                                                       |
| ----------------------------- | ------------------------------------- | ---------------------------------------------------------------------------- |
| Book showing a notebook       | Keep `outputs: all` and omit `reads`  | Each state's notebook snapshot keeps every cell's output and console         |
| Report showing selected cells | List cell IDs in `outputs`            | Each state keeps notebook structure and the listed cells' output and console |
| Chart or data application     | Set `outputs: []` and declare `reads` | Each state stores typed media files that consumers fetch independently       |

Each named read records the variable revision, actual media type, SHA-256 digest, and byte length. A consumer can fetch one read's bytes without downloading any other read in the state.

## Data media types vs display form

Requesting a concrete media type asks for data:

- `application/json` converts values (including Pydantic models, dataclasses, dates, enums, NumPy arrays, and dataframes) through data **rules**, ignoring display methods such as `_repr_json_()`.
- `application/vnd.apache.arrow.stream` encodes tables or lists of records as an Arrow IPC stream.
- `image/svg+xml`, `image/png`, and `application/pdf` render figures and charts through their library renderers or media rules.

Omitting `accept`, passing an empty list, or requesting `*/*` asks for the **display form**: the visual **representation** the host or `represent()` chooses for the value (such as marimo's `_mime_()`, an IPython `_repr_*_()` bundle, a matplotlib PNG, or `text/plain`).

## Transforms, rules, and read problems

A **transform** is deterministic Python source applied after the JSON Pointer to derive the value to represent, such as `lambda orders: orders[-5:]`, without mutating the notebook's live object. **Rules** (`Rules` files or `RuleSet` objects) define deterministic type-to-data (`rules.data`) and type-to-media (`rules.media`) converters that run ahead of `DEFAULT_RULES`.

When a value has no representation in the accepted types, the read fails with `not-acceptable` (status 406) naming the failing path, type, available media types, and the exact `rules.data(...)`, `rules.media(...)`, or `accept` fix. With `record(..., record_read_problems=True)`, the recorder stores three value-specific host errors as **read problems** beside successful reads: missing pointer target (404), no acceptable representation (406), and representation exceeding the member budget (413). Errors caused by caller code or host failures, including `nondeterministic` (409) and `read-failed` (500), always fail the recording.

Next: try pointers, transforms, and custom rules in [Read values with transforms and rules](../guide/read-values), or look up the full contract in [Values, transforms, and rules](../reference/python/values).
