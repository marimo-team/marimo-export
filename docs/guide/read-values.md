---
title: "Read values, transforms, and rules"
description: "Extract nested fields with JSON Pointer, transform data, convert custom Python types with rules, and request JSON, Arrow, SVG, PNG, or PDF."
---

# Read values, transforms, and rules

Need a nested field, filtered slice, rendered chart, or custom Python class from
a notebook variable? Test the read live with `marimo-export read`, then put the
same fields in your recording plan.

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

```yaml
reads:
  heading:
    variable: summary
    pointer: /label
    transform: "lambda text: text.upper()"
    accept: [application/json]
```

## Choose data formats vs display form

List concrete media types in `accept` in preference order to ask for data or
rendered images:

- `application/json` for structured values and
  [Vega-Lite](https://vega.github.io/vega-lite/) chart specs.
- `application/vnd.apache.arrow.stream` for tables as an
  [Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format)
  (a binary columnar format).
- `image/svg+xml`, `image/png`, or `application/pdf` for figures and charts.

Omit `accept` in a plan (or pass `*/*`) to keep marimo's **display form**. On
the CLI, `read` defaults to `application/json`, so pass `--accept '*/*'` for
display form.

Listing several types picks the first format the value supports:

```yaml
reads:
  chart:
    variable: performance
    accept: [image/svg+xml, image/png]
```

Install chart renderers in the notebook's Python environment (for example,
`vl-convert-python` for Vega-Lite images). See
[Reads and representations](../concepts/outputs-and-representations) for how
data and display formats differ.

## Narrow and reshape values with pointers and transforms

A read runs three steps: look up `variable`, step into nested items with
`pointer` ([JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901), such as
`/rows/0`), and apply an optional `transform` callable before encoding.

A transform can be an inline Python expression or `file.py:function` (resolved
relative to the plan's folder, or the working directory on the CLI):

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

Transforms receive the notebook's live object and must be deterministic without
mutating it. Return a new value such as `sorted(rows)` instead of calling
`rows.sort()`. The host runs transformed reads twice and fails with
`nondeterministic` if the bytes differ.

## Convert custom Python types with rules

If a value contains a custom class with no built-in converter, the read fails
with `not-acceptable` (HTTP 406) and prints the failing path, type, and a
ready-to-paste rule:

```text
error: builtins:dict has no representation as application/json. The item at /total is a billing:Money with no data rule. Fix: rules.data("billing:Money", lambda value: {"amount": value.amount, "currency": value.currency}).
  Path       /total
  Type       billing:Money
  Fix        rules.data("billing:Money", lambda value: {"amount": value.amount, "currency": value.currency})
  Available  */*
```

Put your converters in `rules.py` inside a `register(rules)` function:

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

`rules.data` converts a class at any depth in JSON or Arrow data, while
`rules.media` encodes a root value directly. String keys like `"billing:Money"`
match lazily without eager imports. Pass rules files in your plan or with
`--rules` (later files win on the same type, ahead of `DEFAULT_RULES`):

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

## Size figures and handle large tables

Set `size` in points (1/72 inch) to render a matplotlib figure or Vega-Lite
chart at a publication dimension:

```yaml
reads:
  figure:
    variable: performance
    accept: [image/svg+xml, image/png]
    size: { width: 251.3 }
```

JSON encoding stops at `MAX_JSON_VALUES` (100,000 values), and reads enforce
`member_bytes` (64 MiB default). For tables that may outgrow JSON in some
states, list Arrow as a fallback:

```yaml
reads:
  prices:
    variable: selected_prices
    accept: [application/json, application/vnd.apache.arrow.stream]
```

Next: read or capture from an open session in
[Use a running notebook](live-notebooks), or check built-in rules in
[Values, transforms, and rules](../reference/python/values).
