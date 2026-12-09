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
import { buildReadCode } from "@marimo-team/marimo-export/internal/read-program";

const code = buildReadCode(
  {
    nonce: crypto.randomUUID(),
    name: "summary",
    tokens: ["rows"],
    accept: ["application/json"],
    size: null,
    limit: 1024,
    start: 0,
    slice: 1024,
  },
  { transform: { source: "lambda rows: len(rows)" } },
);
```

Submit `code` through `runtime.execute` and follow the accepted run and its
scratch execution. For `summary = {"rows": [3, 9, 4]}`, the result is
`application/json` media. Parse the media's text, match its `read` field to
the nonce, and base64-decode its `data` field to obtain the byte `3`.

## Transform and rules

`buildReadCode(request, { transform, rules })` carries Python source into the
program. The program selects the variable and the `tokens`, applies the
[transform](python/values#transform), and represents the result with the
[rules](python/values#rules) ahead of the default rules.

| Option      | Shape                                                                                         |
| ----------- | --------------------------------------------------------------------------------------------- |
| `transform` | `{ source, call?, filename? }`. Without `call`, `source` is one expression that is a callable |
| `rules`     | `[{ source, filename? }]`. Each source defines `register(rules)`. A later source wins         |

Each source runs in a fresh private namespace on every call. `filename` names
the source in errors. A `language` other than `"python"` throws a `TypeError`.

## Request

| Field    | Meaning                                                                                                                          |
| -------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `nonce`  | Fresh nonempty string for this scratch execution.                                                                                |
| `name`   | Name of the variable in the notebook namespace.                                                                                  |
| `tokens` | Decoded [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) tokens. An empty array selects the whole value.                   |
| `accept` | Ordered media types. A concrete type asks for data. An empty list or a selected `*/*` returns the value for the host to display. |
| `size`   | `null` or a drawing size for a figure or chart, with `width` or `height` in points.                                              |
| `limit`  | Maximum byte length of the complete representation.                                                                              |
| `start`  | Byte offset of this slice, beginning at zero.                                                                                    |
| `slice`  | Positive maximum byte length to return in this call.                                                                             |

## Result

An explicit representation returns an envelope with `read`, `kind: "bytes"`,
`mimetype`, `size`, `sha256`, `start`, `data`, `width`, and `height`.
`sha256` identifies the complete representation. `data` is the base64 text of
the requested slice. The envelope's `mimetype` is the concrete `accept` entry
that answered. Width and height are display dimensions in CSS pixels
when known, or `null`.

For subsequent slices, request the selected media type and advance `start` by
the decoded byte count. Check the variable revision, media type, total size,
and digest across calls. Verify the assembled bytes against `sha256`. A native
rendering returns the value for the host to display through its normal output
protocol, and answers the `*/*` entry. Errors produced by the program carry `read`, `kind: "error"`,
`code`, and `message`.

| Code               | Meaning                                                                                              |
| ------------------ | ---------------------------------------------------------------------------------------------------- |
| `not-found`        | The variable or a pointer token is missing                                                           |
| `invalid-request`  | A transform or rules source does not load, or a transform is not callable                            |
| `not-acceptable`   | No accepted type has a representation of the value                                                   |
| `too-large`        | Every accepted representation exceeds `limit`, or its JSON form exceeds the JSON value budget        |
| `nondeterministic` | A second run of the whole read gave different bytes, naming the transform or the rules files         |
| `read-failed`      | The transform or a caller rule raised, naming its file and line, or selecting a pointer token raised |

A representation that exceeds `limit`, or a value with no representation in
the accepted types, leaves the next accepted type, including `*/*`. A rule
failure answers `read-failed` at once. A `not-acceptable` or `too-large`
error also carries `path`, the JSON Pointer of the failing item, `value_type`
as `"module:QualName"`, `available` media types, and `fix`, the accept entry,
rule, or transform that answers the read.

When the request carries a transform, or rules that a concrete type used,
the first slice runs the whole read twice before it answers. The second run
loads the rules again in fresh namespaces, applies the transform again, and
walks the same `accept` list. A display answer compares the display form
that `represent()` gives for both values.

A JSON representation carries the integer digits Python serialized.
JavaScript applications that require exact 64-bit IDs should keep that text
or use a lossless JSON parser. The recording manifest and state documents
follow the [portable JSON rules](portable-json).

## Load the source

- Python exposes `read_program_source() -> str` and
  `build_read_code(request, transform=None, rules=()) -> str` from
  `marimo_export.host`, taking a `Transform` and `Rules`.
  `HostClient.read_value()` handles revision tracking, slice assembly, and
  error handling.
- JavaScript exposes `readProgramSource: string` and `buildReadCode(request, options)` from
  `@marimo-team/marimo-export/internal/read-program`. The npm package also
  exports the UTF-8 source file as
  `@marimo-team/marimo-export/internal/read-program.py` for asset pipelines.

The source defines `read_value(namespace, request)`. Both code builders take
a snapshot of the notebook namespace before introducing their helpers.
