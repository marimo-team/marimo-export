---
title: Portable JSON
description: The shared Python and JavaScript value domain, canonical encoding, limits, and published interfaces.
---

# Portable JSON

Portable JSON is the value contract shared by Python producers and browser
consumers. It contains null, booleans, Unicode scalar strings, finite numbers,
arrays, and string-keyed objects that preserve their meaning across Python and
JavaScript.

The Python package publishes runtime conversion and canonical encoding through
`marimo_export.wire`. The JavaScript package `@marimo-team/marimo-export`
applies the same value checks to recording manifests, state documents, and
input vectors, and exports the parser, converter, limits, and types from
`@marimo-team/marimo-export/portable-json`.

## Value contract

```ts
import type { StateDescriptor } from "@marimo-team/marimo-export";
import { portableJsonObject } from "@marimo-team/marimo-export/portable-json";

const inputs: StateDescriptor["inputs"] = portableJsonObject({
  symbols: ["AAPL", "MSFT"],
  window: 30,
});
```

The following values belong to the portable domain.

- `null`, booleans, strings, and finite numbers
- integers from `-9007199254740991` through `9007199254740991`
- dense arrays of portable values
- objects with string keys and portable values

Strings and object keys contain Unicode scalar values. An unpaired UTF-16
surrogate is invalid. Negative zero becomes positive zero during portable
conversion.

The recording reader validates input vectors against this domain.

## Limits

| Boundary                                  |                         Limit |
| ----------------------------------------- | ----------------------------: |
| Container depth below the root            |                           256 |
| Values in one tree, including object keys |                       100,000 |
| Integer magnitude                         | JavaScript safe-integer range |
| Strict JSON number lexeme                 |              1,024 characters |

Conversion rejects sparse arrays, active container cycles, nonfinite numbers,
unsafe integers, invalid Unicode strings, and incompatible object types. A
repeated container reference is copied at each position. Object keys such as
`__proto__` remain own data properties.

## Convert values in Python

```python
from marimo_export.wire import JsonValue, portable_json

source = {"symbols": ["AAPL", "MSFT"], "window": 30}
value: JsonValue = portable_json(source, "inputs")
```

```python
portable_json(value: object, path: str = "value") -> JsonValue
```

`portable_json()` returns detached mutable Python data. Mappings become
dictionaries. Non-string, non-byte sequences become lists. `path` labels a
bounded validation error and has no effect on the returned value.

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
```

The shared encoding rules give each supported value a single UTF-8 byte representation.

- object keys sort by Unicode code point
- insignificant whitespace is absent
- JSON literals are lowercase
- finite numbers use the ECMAScript-compatible spelling
- negative zero encodes as `0`

`parse_canonical_json()` accepts a string or contiguous byte buffer. It rejects
invalid UTF-8, duplicate decoded keys, nonportable values, noncanonical key or
number spelling, whitespace, and any input whose canonical re-encoding differs.

## Recording input equality

Aliases can refer to the same state. A state also has one complete input
vector. Object key order is immaterial when the Python or browser
reader compares two input vectors. Its state and media references identify
the exact file bytes by digest. See [Notebook recordings](recording).
