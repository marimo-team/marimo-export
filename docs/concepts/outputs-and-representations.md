---
title: "Reads and representations"
description: "When to capture cell outputs vs named reads, how data formats differ from display form, and what transforms, rules, and read problems do."
---

# Reads and representations

Should a recording keep rendered cell outputs, extract typed variables, or both?
Keep **cell output** when displaying the notebook itself, add **named reads**
when an app wants typed data or rendered figures under stable names, or combine
both.

```yaml
outputs: []
reads:
  summary: { variable: summary, pointer: /metrics, accept: [application/json] }
  prices: { variable: frame, accept: [application/vnd.apache.arrow.stream] }
  report: { variable: report }
```

## Cell output vs named reads

A **cell output** captures what a cell renders plus its **console** (printed
text and media). A **named read** pulls one bound variable, steps into it with
an optional [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901), runs an
optional **transform**, and encodes the result in an accepted **media type**.

| Goal                          | Plan setting                          | What each state keeps                                    |
| ----------------------------- | ------------------------------------- | -------------------------------------------------------- |
| Publish the whole notebook    | `outputs: all`                        | Every cell's output and console in the notebook snapshot |
| Publish selected cells        | `outputs: [cell_id, ...]`             | Structure plus output and console for listed cells       |
| Power a custom app or chart   | `outputs: []` + `reads`               | Independent hash-named media files fetched on demand     |

Each named read records the variable revision, media type, SHA-256 digest, and
byte length so consumers can load one read without fetching the rest of the
state.

## Data media types vs display form

Concrete media types in `accept` request data:

- `application/json` encodes values through data **rules**, ignoring display
  methods like `_repr_json_()`.
- `application/vnd.apache.arrow.stream` encodes tables as an
  [Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format).
- `image/svg+xml`, `image/png`, and `application/pdf` render charts and figures.

Omitting `accept`, passing `[]`, or requesting `*/*` asks for **display form**:
the visual **representation** marimo or `represent()` picks (such as `_mime_()`,
IPython `_repr_*_()`, matplotlib PNG, or `text/plain`).

## Transforms, rules, and read problems

A **transform** is deterministic Python source run after the JSON Pointer
without mutating the live notebook object. **Rules** (`Rules` files or
`RuleSet`) register deterministic type-to-data (`rules.data`) and type-to-media
(`rules.media`) converters checked ahead of `DEFAULT_RULES`.

When no accepted format works, a read fails with `not-acceptable` (406) and
prints the failing path, type, available types, and fix. With
`record(..., record_read_problems=True)`, three value-specific host errors save
as **read problems** beside successful reads: missing pointer target (404), no
acceptable format (406), and size budget exceeded (413). Caller-code and host
errors (including `nondeterministic` 409 and `read-failed` 500) always abort
recording.

Next: [Recordings](./recordings).
