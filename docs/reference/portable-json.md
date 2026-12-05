---
title: "Portable JSON"
description: "The shared Python and JavaScript portable JSON value domain, limits, canonical encoding, and APIs."
---

# Portable JSON

Contract for the strict JSON subset shared identically between Python
(`marimo_export.wire`) and JavaScript
(`@marimo-team/marimo-export/portable-json`).

```ts
import type { StateDescriptor } from "@marimo-team/marimo-export";
import { portableJsonObject } from "@marimo-team/marimo-export/portable-json";

const inputs: StateDescriptor["inputs"] = portableJsonObject({
  symbols: ["AAPL", "MSFT"],
  window: 30,
});
```

## Value contract

Portable JSON admits only values that round-trip identically between Python and
JavaScript:

- `null`, booleans, Unicode scalar strings (unpaired UTF-16 surrogates are
  rejected), and finite numbers
- integers from `-9007199254740991` through `9007199254740991` (JavaScript safe
  integers)
- dense arrays of portable values
- string-keyed objects of portable values

Negative zero (`-0`) normalizes to `0`. Sparse arrays, reference cycles, `NaN`,
infinities, unsafe integers, unpaired surrogates, and non-JSON types are
rejected. Repeated non-cyclic containers copy at each site, and keys such as
`__proto__` stay own data properties.

## Limits

| Boundary                                                      |                                     Limit |
| ------------------------------------------------------------- | ----------------------------------------: |
| Container depth below root (`MAX_JSON_DEPTH`)                 |                                     `256` |
| Values in one tree, including object keys (`MAX_JSON_VALUES`) |                                 `100,000` |
| Integer magnitude                                             | `-9007199254740991` to `9007199254740991` |
| Strict JSON number lexeme                                     |                        `1,024` characters |

## Python API

```python
from marimo_export.wire import (
    FrozenJsonObject,
    FrozenJsonValue,
    JsonValue,
    freeze_json,
    portable_json,
)

value: JsonValue = portable_json({"symbols": ["AAPL", "MSFT"], "window": 30}, "inputs")
frozen: FrozenJsonValue = freeze_json(value)
```

- `portable_json(value: object, path: str = "value") -> JsonValue`: returns a
  detached mutable tree (`dict` for mappings, `list` for non-string/non-byte
  sequences). `path` labels validation errors (`TypeError` or `ValueError`).
- `freeze_json(value: JsonValue) -> FrozenJsonValue`: returns a recursively
  immutable view (`tuple` for lists, `MappingProxyType` for dicts).
- Types: `JsonValue`, `FrozenJsonValue`, `FrozenJsonObject`.

## Canonical JSON in Python

```python
from marimo_export.wire import (
    canonical_json_bytes,
    canonical_json_sha256,
    parse_canonical_json,
)

inputs = {"items": [1, -0.0], "label": "ready"}
assert canonical_json_bytes(inputs) == b'{"items":[1,0],"label":"ready"}'
assert len(canonical_json_sha256(inputs)) == 64
assert parse_canonical_json(b'{"items":[1,0],"label":"ready"}') == {"items": [1, 0], "label": "ready"}
```

- `canonical_json_bytes(value: object, path: str = "value") -> bytes`: validates
  portable JSON and returns canonical UTF-8 bytes (keys sorted by Unicode code
  point, no extra whitespace, lowercase literals, ECMAScript-compatible finite
  numbers, `-0` as `0`).
- `canonical_json_sha256(value: object, path: str = "value") -> str`: lowercase
  64-hex SHA-256 of `canonical_json_bytes(value, path)`.
- `parse_canonical_json(data: str | bytes | bytearray | memoryview, path: str = "value") -> JsonValue`:
  decodes a string or C-contiguous buffer and rejects bad UTF-8, duplicate keys,
  non-portable values, extra whitespace, non-canonical key order or number
  spelling, or any input whose canonical re-encoding differs.

## JavaScript API

Import from `@marimo-team/marimo-export/portable-json`:

```ts
import {
  MAX_JSON_DEPTH,
  MAX_JSON_VALUES,
  parsePortableJson,
  parseStrictJson,
  portableJsonObject,
  portableJsonValue,
} from "@marimo-team/marimo-export/portable-json";
import type {
  JsonObject,
  JsonPrimitive,
  JsonValue,
} from "@marimo-team/marimo-export/portable-json";

const parsed: JsonValue = parsePortableJson('{"days":30}');
const inputs: JsonObject = portableJsonObject(parsed, "inputs");
```

| Export               | Signature and contract                                                                                                                                                                            |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `parsePortableJson`  | `(text: string) => JsonValue`. Parses strict JSON into a frozen detached portable value. Throws `SyntaxError` or `TypeError` on invalid input.                                                    |
| `parseStrictJson`    | `(text: string, maximumValues?: number) => JsonValue`. Parses one JSON value, rejecting duplicate keys, trailing data, precision-losing fractional numbers, and limit violations (`SyntaxError`). |
| `portableJsonValue`  | `<Input>(input: Input, path?: string, maximumValues?: number) => JsonValue`. Returns a frozen detached portable value (`path` defaults to `"value"`). Throws `TypeError` on violations.           |
| `portableJsonObject` | `<Input>(input: Input, path?: string, maximumValues?: number) => JsonObject`. Same as `portableJsonValue`, requiring a plain object root (`TypeError` otherwise).                                 |
| `MAX_JSON_DEPTH`     | `256`                                                                                                                                                                                             |
| `MAX_JSON_VALUES`    | `100_000`                                                                                                                                                                                         |
| Types                | `JsonPrimitive`, `JsonValue`, `JsonObject`                                                                                                                                                        |

## Recording input equality

Multiple aliases can point to one state, while every state has one complete
input vector. Both `open_recording` (Python) and `openRecording` / `valueKey`
(JavaScript) compare input vectors by portable JSON canonical equality,
independent of key order. See [Recording format](recording).
