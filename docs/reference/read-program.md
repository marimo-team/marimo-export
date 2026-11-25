---
title: Runtime value read program
description: Load the packaged Python read program in a notebook host or Pyodide worker.
---

# Runtime value read program

Use `buildReadCode()` to read a live Python variable from a browser host that
offers [`runtime.execute`](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md#execution).
The npm package includes the Python source used by the [Python host client](python/host-client).
A [Pyodide](https://pyodide.org/en/stable/) worker can execute it in the notebook's
Python environment.

```ts
import { buildReadCode } from "@marimo-team/marimo-export/read-program";

const code = buildReadCode({
  nonce: crypto.randomUUID(),
  name: "summary",
  tokens: ["count"],
  accept: ["application/json"],
  size: null,
  limit: 1024,
  start: 0,
  slice: 1024,
});
```

Submit `code` through `runtime.execute` and follow the accepted run and its
scratch execution. For `summary = {"count": 42}`, the result is
`application/json` media. Parse the media's text, match its `read` field to
the nonce, and base64-decode its `data` field to obtain the two bytes `42`.

## Request

| Field    | Meaning                                                                                                        |
| -------- | -------------------------------------------------------------------------------------------------------------- |
| `nonce`  | Fresh nonempty string for this scratch execution.                                                              |
| `name`   | Name of the variable in the notebook namespace.                                                                |
| `tokens` | Decoded [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) tokens. An empty array selects the whole value. |
| `accept` | Ordered media types. An empty list or a selected `*/*` asks the host to render the value.                      |
| `size`   | `null` or a drawing size for a figure or chart, with `width` or `height` in points.                            |
| `limit`  | Maximum byte length of the complete representation.                                                            |
| `start`  | Byte offset of this slice, beginning at zero.                                                                  |
| `slice`  | Positive maximum byte length to return in this call.                                                           |

## Result

An explicit representation returns an envelope with `read`, `kind: "bytes"`,
`mimetype`, `size`, `sha256`, `start`, `data`, `width`, and `height`.
`sha256` identifies the complete representation. `data` is the base64 text of
the requested slice. Width and height are display dimensions in CSS pixels
when known, or `null`.

For subsequent slices, request the selected media type and advance `start` by
the decoded byte count. Check the variable revision, media type, total size,
and digest across calls. Verify the assembled bytes against `sha256`. A native
rendering returns the value for the host to display through its normal output
protocol. Errors produced by the program carry `read`, `kind: "error"`,
`code`, and `message`.

A JSON representation carries the integer digits Python serialized.
JavaScript applications that require exact 64-bit IDs should keep that text
or use a lossless JSON parser. The recording manifest and state documents
follow the [portable JSON rules](portable-json).

## Load the source

- Python exposes `read_program_source() -> str` and `build_read_code(request) -> str`
  from `marimo_export.host`. `HostClient.read_value()` handles revision tracking,
  slice assembly, and error handling.
- JavaScript exposes `readProgramSource: string` and `buildReadCode(request)` from
  `@marimo-team/marimo-export/read-program`. The npm package also exports the
  UTF-8 source file as `@marimo-team/marimo-export/read-program.py` for asset
  pipelines.

The source defines `read_value(namespace, request)`. Both code builders take
a snapshot of the notebook namespace before introducing their helpers.
