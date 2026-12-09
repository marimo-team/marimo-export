---
title: "Read values with transforms and rules"
description: "Select nested values with JSON Pointer, transform data, add custom type rules, and request JSON, Arrow, SVG, PNG, or PDF."
---

# Read values with transforms and rules

Extract any notebook variable in a chosen media type, select nested fields with
a pointer, reshape values with a transform, and teach marimo-export how to
convert custom Python types with rules.

Test a read live against a notebook before adding it to a recording plan:

```bash
uv run marimo-export read report.py summary \
  --pointer /label \
  --transform "lambda text: text.upper()" \
  --accept application/json
```

```text
Variable  summary
Pointer   /label
Revision  237ca580-1662-48fe-a9a5-6e47793c36e6 update 0
Media     application/json, 13 B

"LAST 7 DAYS"
```

The same read belongs under `reads` in a recording plan:

```yaml
reads:
  heading:
    variable: summary
    pointer: /label
    transform: "lambda text: text.upper()"
    accept: [application/json]
```

## Request data vs display form

List concrete media types in `accept` in preference order to ask for data:

- `application/json` for structured values and [Vega-Lite](https://vega.github.io/vega-lite/)
  declarative chart specifications.
- `application/vnd.apache.arrow.stream` for tabular data encoded as an
  [Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format),
  a binary columnar format for tables.
- `image/svg+xml`, `image/png`, or `application/pdf` for figures and charts.

Omit `accept` in a plan, or pass `*/*`, to capture the value's **display form**
(the visual presentation marimo renders for that object). On the CLI, `read`
defaults to `application/json`, so pass `--accept '*/*'` for the display form.
When you list multiple media types, the host returns the first type the value
supports:

```yaml
reads:
  chart:
    variable: performance
    accept: [image/svg+xml, image/png]
```

Install image renderers in the notebook's Python environment.
For example, rendering a Vega-Lite chart to SVG, PNG, or PDF requires
`vl-convert-python` in the notebook environment.

## Select and transform a value

A read resolves in three steps:

1. Look up `variable` in the notebook's current revision.
2. Navigate into nested mappings, sequences, or attributes with `pointer`, a
   [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) string (RFC 6901)
   such as `/rows/0`.
3. Run an optional `transform` callable on the selected value before
   representation.

A transform can be an inline Python expression that evaluates to a callable, or
a `file.py:function` reference:

```yaml
reads:
  recent_orders:
    variable: orders
    pointer: /rows
    transform: "lambda rows: rows[-5:]"
    accept: [application/json]
  sorted_orders:
    variable: orders
    transform: views.py:latest
    accept: [application/json]
```

File references resolve relative to the recording plan's folder, or relative to
the current working directory when passed to `marimo-export read --transform`.

Transforms must be deterministic and must leave their input unchanged. A
transform receives the notebook's live value, so `rows.sort()` reorders the
notebook's own list, and on a borrowed host the author's session keeps that
change. Return a new object such as `sorted(rows)`. The host runs a read with a
transform twice and fails it with `nondeterministic` when the two runs give
different bytes.

## Add rules for custom types

When a value contains a custom class with no built-in converter, the read fails
with `not-acceptable` (HTTP 406) and prints the failing path, type, available
media types, and a suggested rule:

```text
error: builtins:dict has no representation as application/json. The item at /total is a billing:Money with no data rule. Fix: rules.data("billing:Money", lambda value: {"amount": value.amount, "currency": value.currency}).
  Path       /total
  Type       billing:Money
  Fix        rules.data("billing:Money", lambda value: {"amount": value.amount, "currency": value.currency})
  Available  */*
```

Define a `Rules` file with a `register(rules)` function that registers
type-to-data converters (`rules.data`) or root type-to-media converters
(`rules.media`). Save this as `rules.py`:

```python
def register(rules):
    rules.data(
        "billing:Money",
        lambda value: {"amount": value.amount, "currency": value.currency},
    )
    rules.media(
        "billing:Invoice",
        "text/plain",
        lambda invoice: f"{invoice.number}: {invoice.total.amount}",
    )
```

Using a `"module:QualName"` string key matches the class lazily once that
module is loaded in the notebook without importing it eagerly. Pass the file in
a recording plan (resolved relative to the plan's folder) or on the CLI:

```yaml
rules: [rules.py]
reads:
  summary:
    variable: checkout
    accept: [application/json]
```

```bash
uv run marimo-export read report.py checkout --rules rules.py --accept application/json
```

When you list multiple `Rules` files, a later file takes precedence for the same
type, and your rules run ahead of `DEFAULT_RULES`.

## Size figures and stay within limits

Set `size` in points (1/72 inch) on a plan read to draw a matplotlib figure or
Vega-Lite chart at a target publication width or height while preserving text
point sizes:

```yaml
reads:
  figure:
    variable: performance
    accept: [image/svg+xml, image/png]
    size: { width: 251.3 }
```

JSON encoding stops at `MAX_JSON_VALUES` (100,000 JSON values) and reads
enforce the recording's byte budget (`member_bytes`, 64 MiB by default). For
tables that may grow past the JSON limit in some states, list a compact
fallback media type after JSON:

```yaml
reads:
  prices:
    variable: selected_prices
    accept: [application/json, application/vnd.apache.arrow.stream]
```

When a table exceeds `MAX_JSON_VALUES`, `represent()` moves to the next entry
in `accept` and encodes the table as an Arrow IPC stream.

For the mental model behind cell outputs and named reads, see
[Reads and representations](../concepts/outputs-and-representations). For the
complete Python contract and built-in rules, see
[Values, transforms, and rules](../reference/python/values).
