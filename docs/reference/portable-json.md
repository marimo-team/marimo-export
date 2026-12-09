---
title: "Portable JSON"
description: "The shared Python and JavaScript portable JSON value domain, limits, canonical encoding, and APIs."
---

# Portable JSON

Validate and canonically encode JSON values that preserve identical meaning across Python producers (`marimo_export.wire`) and JavaScript consumers (`@marimo-team/marimo-export/portable-json`).

```ts
import type { StateDescriptor } from "@marimo-team/marimo-export";
import { portableJsonObject } from "@marimo-team/marimo-export/portable-json";

const inputs: StateDescriptor["inputs"] = portableJsonObject({
  symbols: ["AAPL", "MSFT"],
  window: 30,
});
```

## Value contract

Portable JSON permits only values that round-trip cleanly between Python and JavaScript:

- `null`, booleans, strings of Unicode scalar values (unpaired UTF-16 surrogates are invalid), and finite numbers
- integers from `-9007199254740991` through `9007199254740991` (JavaScript safe-integer range)
- dense arrays of portable values
- string-keyed objects of portable values

Negative zero (`-0`) normalizes to `0`. Sparse arrays, active container cycles, `NaN`, infinities, unsafe integers, unpaired surrogates, and non-JSON object types are rejected. Repeated non-cyclic container references are copied at each position, and object keys such as `__proto__` stay own data properties.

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

- `portable_json(value: object, path: str = "value") -> JsonValue`: Returns a detached mutable Python tree. Mappings become `dict` and non-string, non-byte sequences become `list`. `path` labels validation errors (`TypeError` or `ValueError`).
- `freeze_json(value: JsonValue) -> FrozenJsonValue`: Returns a recursively immutable view (`tuple` for lists, `MappingProxyType` for dicts).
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

- `canonical_json_bytes(value: object, path: str = "value") -> bytes`: Validates `value` as portable JSON and returns canonical UTF-8 bytes (keys sorted by Unicode code point, no insignificant whitespace, lowercase literals, ECMAScript-compatible finite numbers, `-0` encoded as `0`).
- `canonical_json_sha256(value: object, path: str = "value") -> str`: Returns the 64-character lowercase SHA-256 hex digest of `canonical_json_bytes(value, path)`.
- `parse_canonical_json(data: str | bytes | bytearray | memoryview, path: str = "value") -> JsonValue`: Decodes a string or C-contiguous byte buffer and rejects invalid UTF-8, duplicate keys, non-portable values, whitespace, non-canonical key order or number spelling, or any input whose canonical re-encoding differs.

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

| Export               | Signature and contract                                                                                                                                                                                           |
| -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `parsePortableJson`  | `(text: string) => JsonValue`. Parses strict JSON and returns a frozen detached portable value. Throws `SyntaxError` or `TypeError` on invalid input.                                                            |
| `parseStrictJson`    | `(text: string, maximumValues?: number) => JsonValue`. Parses one JSON value while rejecting duplicate object keys, trailing content, precision-losing fractional numbers, and limit violations (`SyntaxError`). |
| `portableJsonValue`  | `<Input>(input: Input, path?: string, maximumValues?: number) => JsonValue`. Returns a frozen detached portable value (`path` defaults to `"value"`). Throws `TypeError` on violations.                          |
| `portableJsonObject` | `<Input>(input: Input, path?: string, maximumValues?: number) => JsonObject`. Same as `portableJsonValue`, requiring a plain object root (`TypeError` otherwise).                                                |
| `MAX_JSON_DEPTH`     | `256`                                                                                                                                                                                                            |
| `MAX_JSON_VALUES`    | `100_000`                                                                                                                                                                                                        |
| Types                | `JsonPrimitive`, `JsonValue`, `JsonObject`                                                                                                                                                                       |

## Recording input equality

Multiple aliases can point to one state, while every state has one complete input vector. Both Python (`open_recording`) and JavaScript (`openRecording` / `valueKey`) compare input vectors under portable JSON canonical equality, independent of object key order. See [Recording format](recording).
