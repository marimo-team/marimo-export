# Portable JSON

A state alias resolves directly to an entry in `recording.json`. To resolve
a complete input vector instead, the Python and browser readers compare
canonical portable JSON. Different object key orders identify the same state.

Portable input trees contain nulls, booleans, Unicode scalar strings, finite
numbers, arrays, and objects with string keys. Integers must fit inside
JavaScript's safe range. Negative zero normalizes to zero. The Python and
TypeScript readers reject duplicate decoded keys, invalid Unicode, and
values beyond the shared nesting and count limits.

The [portable JSON reference](../../docs/reference/portable-json.md) owns the
value and canonical-number rules. Python implements them in
[`_json.py`](../../packages/python/src/marimo_export/_json.py) and
[`wire.py`](../../packages/python/src/marimo_export/wire.py).
[`packages/js/src/portable-json/`](../../packages/js/src/portable-json/)
implements strict parsing and conversion for `@marimo-team/marimo-export`
and publishes them at `@marimo-team/marimo-export/portable-json`.

Keep input identity separate from file integrity. Recording member digests
cover the exact stored bytes, including whitespace in a valid JSON state
document. A publisher that reformats a state document must update its
manifest reference.

Changes to these rules need common cases under
[`tests/fixtures/canonical-json`](../../tests/fixtures/canonical-json/) and
the [recording protocol](../../protocols/recording/). Exercise both
reader implementations and their packed consumers as described in
[validation](../validation.md).
