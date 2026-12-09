---
title: "Runtime value read program"
description: "Build and run the packaged Python read program in a browser or Pyodide host via runtime.execute."
---

# Runtime value read program

Use `buildReadCode()` (JavaScript) or `build_read_code()` (Python) to read a live Python variable inside a host that exposes [`runtime.execute`](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md#execution), including a [Pyodide](https://pyodide.org/en/stable/) worker (CPython compiled to WebAssembly in the browser).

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

Submit `code` through `runtime.execute` and follow the accepted run's scratch execution. For `summary = {"rows": [3, 9, 4]}`, the scratch execution outputs `application/json` media whose `read` matches `nonce` and whose base64-decoded `data` is the byte `3`.

## Transform and rules

```ts
function buildReadCode(
  request: ReadProgramRequest,
  options?: {
    readonly transform?: {
      readonly source: string;
      readonly call?: string | null;
      readonly language?: string;
      readonly filename?: string;
    } | null;
    readonly rules?: ReadonlyArray<{
      readonly source: string;
      readonly language?: string;
      readonly filename?: string;
    }>;
  },
): string;
```

Carries Python `transform` and `rules` source into the read program. The program selects the variable and `tokens`, runs the [transform](python/values#transform), and encodes the result using the supplied [rules](python/values#rules) ahead of `DEFAULT_RULES`.

| Option      | Contract                                                                                                                                                     |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `transform` | `{ source, call?, language?, filename? }`. Without `call`, `source` is one expression evaluating to a callable. `filename` defaults to `"<transform>"`.      |
| `rules`     | Array of `{ source, language?, filename? }`. Each source defines `register(rules)`. Later entries win for the same type. `filename` defaults to `"<rules>"`. |

Each source runs in a fresh private namespace on every call. Passing a `language` other than `"python"` throws `TypeError` in JavaScript (`ValueError` in Python).

## Request

| Field    | Type                          | Meaning                                                                                                                 |
| -------- | ----------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `nonce`  | `string`                      | Fresh nonempty string identifying this scratch execution                                                                |
| `name`   | `string`                      | Bound variable name in the notebook namespace                                                                           |
| `tokens` | `string[]`                    | Decoded [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) (RFC 6901) path tokens. Empty selects the whole variable |
| `accept` | `string[]`                    | Ordered media types. Concrete types ask for data. Empty or matched `*/*` returns the value for display form             |
| `size`   | `{ width?, height? } \| null` | Optional drawing size in points (1/72 inch) for a figure or chart                                                       |
| `limit`  | `number`                      | Maximum byte length of the complete representation                                                                      |
| `start`  | `number`                      | Byte offset of this slice, starting at `0`                                                                              |
| `slice`  | `number`                      | Positive maximum byte length to return in this call                                                                     |

## Result

A concrete representation returns a `ReadProgramEnvelope` with `read` (matching `nonce`), `kind: "bytes"`, `mimetype`, `size`, `sha256` (digest of the full representation), `start`, `data` (base64 slice), `width`, and `height` (CSS pixels or `null`).

For subsequent slices, request the chosen `mimetype` and advance `start` by the decoded byte count. Verify the variable revision, `mimetype`, `size`, and `sha256` across slices, then verify the assembled bytes against `sha256`. A display form answer returns the value for the host to render via its normal output protocol and answers `*/*`.

Program errors return `{ read, kind: "error", code, message }` with optional `path` (JSON Pointer), `value_type` (`"module:QualName"`), `available` media types, and `fix`:

| `code`             | Meaning                                                                             |
| ------------------ | ----------------------------------------------------------------------------------- |
| `not-found`        | Variable or JSON Pointer token is missing                                           |
| `invalid-request`  | Transform or `Rules` Python code fails to load, or transform is not callable        |
| `not-acceptable`   | No accepted media type represents the value                                         |
| `too-large`        | Every accepted representation exceeds `limit` or `MAX_JSON_VALUES`                  |
| `nondeterministic` | Second run of the read produced different bytes (names transform or rules files)    |
| `read-failed`      | Transform, supplied rule, or pointer step raised an exception (names file and line) |

When a concrete type is unavailable or exceeds `limit`, the program tries the next `accept` entry (including `*/*`). A raising supplied rule returns `read-failed` immediately. For any read carrying a transform or supplied rules used by a concrete type, slice `0` executes the full read twice in fresh namespaces and checks identical output bytes (for display form, comparing `represent()`'s display output).

JSON reads serialize full integer digits from Python. Use a lossless JSON parser in JavaScript when consuming exact 64-bit integer IDs. Manifests and state documents follow [Portable JSON](portable-json).

## Load the source

- **Python (`marimo_export.host`)**:
  - `read_program_source() -> str`
  - `build_read_code(request: Mapping[str, object], transform: Transform | None = None, rules: Iterable[Rules] = ()) -> str`
  - `HostClient.read_value()` manages revision checks, slice assembly, and error mapping.
- **JavaScript (`@marimo-team/marimo-export/internal/read-program`)**:
  - `readProgramSource: string`
  - `buildReadCode(request, options)`
  - Raw UTF-8 Python file for bundlers: `@marimo-team/marimo-export/internal/read-program.py`

The source defines `read_value(namespace, request)`. Both builders snapshot `globals()` before defining helper names.
