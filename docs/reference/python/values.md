---
title: Select and represent values
description: Parse value selectors, resolve them against notebook globals, and represent values as data or display media with rules.
---

# Select and represent values

`marimo_export.values` selects a value from a Python namespace and renders it
as a requested media type. In a [recording plan](../recording-plan), identify a
bound variable by name and a nested value by JSON Pointer. Use the functions on
this page when working directly with Python objects.

```python
from marimo_export.values import Size, ValueSelector, represent

figure = ValueSelector("report.figure").resolve(globals())
pdf = represent(figure, ["application/pdf", "image/svg+xml"], size=Size(251.3))
assert pdf.media_type == "application/pdf"

rows = represent(ValueSelector("daily").resolve(globals()), ["application/json"])
```

The module imports only the Python standard library. A host can load its source
where marimo-export is not installed, such as a
[Pyodide](https://pyodide.org/) worker that runs a notebook in the browser.

## `ValueSelector`

```python
ValueSelector(source: str) -> ValueSelector
selector.resolve(namespace: Mapping[str, object]) -> object
```

`ValueSelector(source)` parses `source` into a frozen record with `source`,
`root`, and `path`. Selectors with the same source are equal. Each path item is
a `SelectorStep(kind, key)` named tuple, where `kind` is `"attribute"` or
`"item"`.

| Syntax            | Step                                                  |
| ----------------- | ----------------------------------------------------- |
| `report`          | Root: an ASCII identifier                             |
| `.summary`        | Attribute: an identifier that does not start with `_` |
| `[0]`             | Item: a canonical integer from 0 through 2\*\*53 - 1  |
| `["total value"]` | Item: a JSON string                                   |

A selector has no surrounding whitespace, contains at most `MAX_SELECTOR_BYTES`
(4,096) UTF-8 bytes and `MAX_SELECTOR_STEPS` (64) steps, and must be
well-formed Unicode. Other text raises `SelectorError`, a `ValueError`.

`resolve()` reads the root from `namespace`, then applies each step. An
attribute step reads a mapping key when the current value is a mapping that
contains it, and the attribute otherwise. A step from `None` selects `None`, so
`peak.label` reads as missing while `peak` is `None`. It raises `LookupError`
when the root is undefined or a step is unavailable.

## `represent()`

```python
represent(
    value: object,
    accept: Iterable[str],
    *,
    rules: Iterable[Rules | RuleSet] = (),
    scale: float = 2.0,
    size: Size | None = None,
) -> Representation
```

Returns a `Representation` for the first media type in `accept` that the value
supports. A concrete media type asks for data. `*/*`, and an empty `accept`,
ask for the value's display form.

```python
import datetime

import pydantic
from marimo_export.values import represent


class Order(pydantic.BaseModel):
    id: int
    placed: datetime.date


orders = [Order(id=1, placed=datetime.date(2026, 1, 2))]
assert represent(orders, ["application/json"]).data == b'[{"id":1,"placed":"2026-01-02"}]'
table = represent(orders, ["application/vnd.apache.arrow.stream"])
```

| Accepted type                         | Conversion                                                                                                            |
| ------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `application/json`                    | Media rules, then [JSON data](#json-data) through data rules. Display methods such as `_repr_json_()` stay unused     |
| `application/vnd.apache.arrow.stream` | Media rules for tables, then [records as Arrow](#records-as-arrow), after renderers and display methods               |
| `text/plain`, `text/markdown`         | The UTF-8 text of a `str`, through a default media rule, then display methods                                         |
| `application/octet-stream`            | The bytes of a `bytes`, `bytearray`, or `memoryview`, through a default media rule                                    |
| Another concrete type                 | Media rules, then matplotlib and Vega-Lite renderers, then display methods                                            |
| `*/*`                                 | The display form: a matplotlib PNG, marimo's `_mime_()`, the bundle or `_repr_*_()` type, or `text/plain` of `repr()` |

For a dataclass `Reading("t1", 2.5)` whose `_repr_json_()` returns
`{"display": "t1"}`, `application/json` gives `{"sensor":"t1","value":2.5}`
and `*/*` gives `{"display":"t1"}`.

Raises `RepresentationError`, a `ValueError`, when the value supports none of
the accepted types. The message names the value's type and each failure. Its
`reasons` attribute holds those sentences without the type. The first failed
conversion also sets these attributes:

| Attribute    | Meaning                                                                       |
| ------------ | ----------------------------------------------------------------------------- |
| `path`       | JSON Pointer of the failing item in the value, such as `/owners/0`            |
| `value_type` | The item's type as `"module:QualName"`                                        |
| `fix`        | The accept entry, rule, or transform that answers the read                    |
| `accept`     | The accepted media types                                                      |
| `available`  | Media types the value offers through rules, renderers, display methods, `*/*` |

`available` lists the concrete types a later read can ask for, then `*/*`.
`_repr_json_()` adds no `application/json`, because explicit JSON never
consults display methods.

Every refusal names a `fix`, and the message ends with it. When the value
offers a concrete type outside `accept`, the fix is that accept entry, such
as `accept "text/plain"` for a string asked for as `image/png`, or
`accept "image/png"` for a matplotlib figure asked for as JSON. Otherwise,
for an object without a data rule, `fix` is the exact call to add, such as
`rules.data("shop.models:Owner", lambda value: {"name": value.name})`, with
the object's public attribute names. Otherwise it is the media rule to add,
such as `rules.media("shop.models:Owner", "image/png", lambda value: ...)`.
When a missing renderer package, such as vl-convert-python, left an accepted
type out of reach, the error is `RepresentationDependencyError`. When a
display method or renderer raised, it is `RepresentationRenderError`.

A caller rule that raises, or a media rule that returns something other than
its media, raises `RepresentationRuleError` at once, before any later
accepted type, including `*/*`. Its message names the rule's source file and
line, `path` names the item the rule converted, and `fix` is `None`. All
three are `RepresentationError` subclasses.

Figures and charts use their library's renderer. A Vega-Lite specification is a
mapping whose `$schema` is a `https://vega.github.io/schema/vega-lite/` URL.
Other values use the
[IPython display methods](https://ipython.readthedocs.io/en/stable/config/integrating.html)
or marimo's [`_mime_()`](https://docs.marimo.io/guides/integrating_with_marimo/displaying_objects/)
method, looked up on the value's type as Python looks up special methods. A
display method that raises leaves its media types unavailable, and
`represent()` tries the next accepted type.

| Value                                   | Media types                                                              |
| --------------------------------------- | ------------------------------------------------------------------------ |
| Matplotlib figure or artist             | `application/pdf`, `image/svg+xml`, `image/png`                          |
| Altair chart or Vega-Lite specification | `application/pdf`, `image/svg+xml`, `image/png` with `vl-convert-python` |
| Value with `_repr_mimebundle_()`        | The types in its bundle                                                  |
| Value with `_repr_*_()`                 | PNG, JPEG, SVG, PDF, HTML, Markdown, or LaTeX, and JSON for `*/*`        |
| Value with marimo's `_mime_()`          | The type it returns                                                      |
| Polars, pandas, or PyArrow table        | `application/vnd.apache.arrow.stream`                                    |
| NumPy array                             | `application/x-npy`                                                      |

`represent()` passes IPython's `include` and `exclude` arguments to
`_repr_mimebundle_()` when its signature takes them, and calls it without
arguments otherwise, as marimo does. Display data for a JSON media type can be
any JSON value, such as an object, an array, a number, or a boolean.

A matplotlib artist, such as an `Axes`, renders its whole figure. Matplotlib
PDF embeds TrueType fonts, which print preflight checks accept, and its PDF and
SVG output omits creation dates and uses constant SVG element IDs, so equal
figures produce equal bytes. An Altair chart renders with all of its rows,
because the image carries no data. vl-convert-python draws charts with its
bundled Vega-Lite release and embeds their fonts in PDF. It numbers those fonts
in varying order, so the PDF bytes of equal charts can differ.

The notebook's own settings stay unchanged. A figure that marimo displays as a
PNG can render as PDF for a typeset document and as SVG for a web page in the
same session.

### `Size`

```python
Size(width: float | None = None, height: float | None = None) -> Size
```

A display size in points, 1/72 inch, such as the width of the column a document
places a figure in or the height a slide row gives an image. Give a `width`, a
`height`, or both. `Size(251.3)` sets the width, and `Size(height=113.4)` sets
the height to 4 cm. `represent()` draws a copy of a matplotlib figure at that
size, so its text keeps the point size the notebook gave it, and leaves the
notebook's figure unchanged. The copy keeps the figure's layout engine, such as
`layout="constrained"`, or takes matplotlib's tight layout when the figure has
none, without padding, so its labels fit inside the size, its ink reaches the
page's edges, and the page has exactly that size. With only a `width` or only a
`height`, the figure keeps its aspect ratio. A figure that Python cannot copy,
such as one in a Pyodide runtime that holds an uncopyable counter, draws at its
own size, and the consumer scales it.

A single or layered Vega-Lite chart draws at the size with `autosize` set to
`fit`, so its axes and legends fit inside the size. With only a `width`, the
chart keeps its own height, and with only a `height`, it keeps its own width.
Compound charts and values drawn by display methods ignore the size.

Each length is a finite number from 1 to `MAX_SIZE_POINTS` (3,600, or 50
inches). Other numbers raise `ValueError`, and other types raise `TypeError`.
A `Size` without a width or a height raises `TypeError`.

### JSON data

`application/json` converts the value with data rules at every depth. The
`DEFAULT_RULES` give these JSON forms:

| Value                                                | JSON                                                       |
| ---------------------------------------------------- | ---------------------------------------------------------- |
| `None`, booleans, text, mappings with text keys      | The same value                                             |
| Lists and tuples                                     | Arrays                                                     |
| Dataclass, attrs, and Pydantic v2 instances          | Objects keyed by field name                                |
| `set` and `frozenset`                                | Arrays of the converted members in [set order](#set-order) |
| Python integers, finite floats, `Decimal`            | Numbers, for a `Decimal` within the range of a float       |
| NaN, and pandas and NumPy `NaT`                      | `null`                                                     |
| `date`, `datetime`, `time`                           | ISO 8601 text, such as `2015-02-04T09:41:00+01:00`         |
| `timedelta`                                          | Seconds                                                    |
| `UUID`                                               | Its hyphenated text                                        |
| `pathlib.PurePath`                                   | Its POSIX path text, such as `data/rows.csv`               |
| `Enum` member                                        | Its value                                                  |
| NumPy scalar or array                                | Its items, with datetimes read in microseconds             |
| pandas, Polars, or PyArrow table with unique columns | A list of row objects keyed by column name                 |
| pandas or Polars series, PyArrow array               | A list of its items                                        |

A JSON read writes integer IDs as decimal digits, including `9223372036854775809`.
Use a lossless JSON parser when consuming large integer IDs in JavaScript.
The [portable JSON rules](../portable-json) apply to input vectors and recording
metadata.

A datetime keeps its wall time and offset. Each value and each object key counts
toward `MAX_JSON_VALUES` (100,000), as in portable JSON. A table or array
beyond the limit fails before its items are read. `represent()` then tries
the next accepted type, so `["application/json",
"application/vnd.apache.arrow.stream"]` answers a 60,000-row Polars frame with
Arrow. When no accepted type answers, it raises `RepresentationTooLarge`, a
`RepresentationError`, whose `available` lists the value's types and whose
`fix` names another accept entry, a pointer, or a transform that filters or
aggregates the value. The host reports `too-large` for this limit. A conversion nests at
most 256 levels. Infinite numbers, mappings with other keys, reference cycles,
and objects without a data rule have no JSON form, and `RepresentationError`
names the item that failed, such as `The item at /total is infinite.`

### Set order

A set has no order of its own, so a conversion sorts its members after data
rules convert them, with the session's caller rules. Equal sets give equal
bytes. Members order by kind, then within a kind:

1. `null`
2. `false`, then `true`
3. Numbers by value, so `{1, 2, 10, 3}` gives `[1,2,3,10]`. Equal numbers
   such as `1` and `1.0` order by their JSON text.
4. Text by Unicode code point
5. Arrays element by element, with a shorter prefix first
6. Objects by their canonical JSON text, with sorted keys

Members that tie, such as two objects with the same items in another key
order, order by their own JSON text, so the bytes never depend on Python's
hash seed.

In an Arrow conversion, members that stay dates, times, durations, decimals,
or bytes follow objects, ordered by type name and then text.

### Records as Arrow

A list of mappings, or of values that data rules reduce to mappings, becomes
an [Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format).
The schema comes from every row, including nested records and lists. Every
row has the same keys, and a key holds one kind of value across rows, with
`null` allowed in any row. A row that disagrees fails with its row and key,
such as `Row 2 has no "score", which earlier rows have.` and the path
`/2/score`. A list item that disagrees names its index too, as `/0/a/1` for
`[{"a": [1, "x"]}]`. Polars writes the stream when the runtime has loaded
it, and PyArrow otherwise. Both give the same schema, the one Polars writes
at its oldest compatibility level.

Data rules convert the values at every depth before the table is built. A
caller rule wins as in JSON. Values without a caller rule keep their Arrow
types:

| Value                              | Arrow column                                                 |
| ---------------------------------- | ------------------------------------------------------------ |
| `int`                              | `int64`                                                      |
| `float`                            | `double`                                                     |
| `str`                              | `large_string`                                               |
| `date`                             | `date32`                                                     |
| `datetime` without a zone          | `timestamp` in microseconds                                  |
| `datetime` with a zone             | `timestamp` in microseconds, in UTC                          |
| `time`                             | `time64` in nanoseconds                                      |
| `timedelta`                        | `duration` in microseconds                                   |
| `Decimal`                          | `decimal128(38, s)`, where `s` is the column's largest scale |
| `bytes`, `bytearray`, `memoryview` | `large_binary`                                               |
| Nested mappings and lists          | `struct` and `large_list` columns                            |

Other values follow the [JSON data](#json-data) forms, so an `Enum` holds its
value and a `UUID` its text. These values fail the conversion with their row
and key, such as `Row 0 holds 12345678901234567890 at "count", beyond a
64-bit integer.` and the path `/0/count`:

- a column that mixes datetimes with and without a zone
- an integer outside the signed 64-bit range
- a `time` with a zone
- a `Decimal` that is NaN or infinite, or that needs more than 38 digits at
  the column's scale

## Rules

```python
from marimo_export.values import RuleSet, represent

rules = RuleSet()
rules.data("shop.models:Owner", lambda owner: {"name": owner.name})
rules.media(dict, "application/vnd.example.totals+json", lambda totals: {"sum": sum(totals.values())})

represent(account, ["application/json"], rules=[rules])
```

A `RuleSet` holds rules by type. `rules.data(type, fn)` makes `fn(value)`
return plain data for a value of `type` at any depth of a JSON or Arrow
conversion. `rules.media(type, media_type, fn)` makes `fn(value)` return the
root value as `media_type`: bytes, plain data for `application/json` or a
`+json` type, or text for another text type. A rule returns `NotImplemented`
to leave the value to the next matching rule.

A caller rule that raises fails the read with `RepresentationRuleError`
naming the rule's file and line, such as
`The application/vnd.apache.arrow.stream rule for pyarrow:Table raised RuntimeError: no arrow (rules.py, line 5).`
That includes `ImportError`. So does a media rule that returns anything
other than its media or `NotImplemented`, and a JSON media rule whose data
has no JSON form, such as an infinite number. A rule of `DEFAULT_RULES` that
raises, such as a table rule when PyArrow is missing, leaves its type
unavailable, as a missing renderer does, and `represent()` tries the next
accepted type.

`type` is a class or a `"module:QualName"` key, such as `"polars:DataFrame"`.
A key matches once its module is in `sys.modules`, and a rule never imports
it. Notebook classes use their notebook module, such as `"__main__:Owner"` in
a marimo kernel. Data rules apply to every value except `None`, `bool`, `int`,
`float`, `str`, `dict`, `list`, and `tuple`.

For one value, `represent()` takes the caller rules first and `DEFAULT_RULES`
last. The rule for the nearest class in the value's method resolution order
wins. For the same class, a later rules source wins over an earlier one.
Every caller rule wins over the defaults, so `rules.data(object, repr)`
converts dates too.

### `Rules`

```python
Rules(source: str, language: str = "python", *, filename: str = "<rules>")
Rules.from_file(path: str | os.PathLike[str]) -> Rules
```

A `Rules` is the source of a module that defines `register(rules)`. A read
loads it in a fresh private namespace and passes it a `RuleSet`. Reads on a
host carry rules as source, so a `RuleSet` built from client callables works
with `represent()` in the client process. `rules.sha256` is the SHA-256 of
the canonical JSON of `language` and `source`.

```python
# rules.py
def register(rules):
    rules.data("shop.models:Owner", lambda owner: {"name": owner.name})
```

A `register()` that raises, or source that does not load, raises `ValueError`
naming the file and line.

### `Transform`

```python
Transform(source: str, call: str | None = None, language: str = "python", *, filename: str = "<transform>")
Transform.from_file(path: str | os.PathLike[str], call: str | None = None) -> Transform
```

A transform turns a read's selected value into the value it represents. A
Python transform runs in a fresh private module namespace on each read. With
`call`, the read applies the function of that name to the value, as in
`Transform.from_file("views.py", "latest")`. Without `call`, `source` is one
expression that evaluates to a callable, such as
`Transform("lambda orders: orders[-5:]")`. A transform returns a value and
`represent()` encodes it. `transform.sha256` is the SHA-256 of the canonical
JSON of `language`, `source`, and `call`. `filename` names the source in
problems and leaves the identity unchanged.

A transform and rules must be deterministic and must leave their input
unchanged. A transform receives the notebook's live value, not a copy, and
rules receive the live value or the transform's result. A transform that
sorts a list in place or adds a key to a dict changes the notebook's
variable without a new revision, so later reads and cells see the change. On
a borrowed host that value belongs to the author's session and stays changed
after the read. Return a new value, as in
`Transform("lambda rows: sorted(rows)")`.

The [scratch value reader](host-client#built-in-marimoadapter) checks
determinism on every read that carries a transform or caller rules. It runs
the whole read twice in the same scratch execution, loading the rules again
in fresh namespaces and walking the same `accept` list, and reports
`nondeterministic` naming the transform's file, or the rules files, when the
bytes differ. A display answer compares the display form `represent()`
gives. So a rule that captures a value, such as a fresh UUID, when
`register()` runs is nondeterministic. It also reads large media in slices
and reports `nondeterministic` when two slices of one revision have
different bytes.

### `Representation`

| Field        | Type          | Meaning                                        |
| ------------ | ------------- | ---------------------------------------------- |
| `media_type` | `str`         | The accepted media type, lowercased            |
| `data`       | `bytes`       | The encoded value. Text media types use UTF-8  |
| `width`      | `int \| None` | Display width of a raster image in CSS pixels  |
| `height`     | `int \| None` | Display height of a raster image in CSS pixels |

A matplotlib PNG displays at 100 CSS pixels per inch of figure size, as marimo
shows figures whatever their DPI, and a chart PNG displays at the chart's size.
`scale` multiplies the pixel density of rendered PNGs and rasterized artists
inside a matplotlib PDF or SVG. At the default `scale=2`, matplotlib draws
a PNG at twice the figure's DPI. Its display width and height come from the
cropped PNG dimensions, rounded to the nearest CSS pixel. A Vega-Lite chart
at the default scale has two image pixels per CSS pixel.

Display methods can report a size through IPython metadata. For a 40 by 20
pixel PNG, `{"width": 300}` returned beside `_repr_png_()` data gives a
display size of 300 by 150 CSS pixels. Supplying both dimensions sets each
explicitly. Media without a reported size, including the PDF and SVG that
`represent()` renders, leave both fields
`None`. A `Representation` raises `ValueError` for a malformed media type or a
size that is not a positive integer, and `TypeError` when `data` is not bytes.

## `normalize_accept()`

```python
normalize_accept(accept: Iterable[str]) -> tuple[str, ...]
```

Returns the accepted media types lowercased and in preference order. Each entry
is a `type/subtype` media type without parameters, or `*/*` for the display
form. An empty list returns `()`, which also asks for the display form. A list
holds at most `MAX_ACCEPTED_MEDIA_TYPES` (32) unique entries, and reading
stops at the first entry past that limit. A bare string raises `TypeError`,
and a duplicate or malformed entry raises `ValueError`.

## `is_text()`

```python
is_text(media_type: str) -> bool
```

Returns whether media of this type is UTF-8 text: `text/*`, JSON and XML types
with their `+json` and `+xml` suffixes, `application/javascript`, and marimo's
error, mimebundle, and traceback types. `marimo_export.is_text` is the same
function, and `isTextMediaType` in `@marimo-team/marimo-export` follows the
same rule.

## `negotiate()`

```python
negotiate(accept: Iterable[str], offers: Sequence[str]) -> int | None
```

Returns the index of the offer that answers `accept`, or `None`. Each offer is
the accept entry that produced an answer: a concrete media type for data, or
`*/*` for the display form. The function walks `accept` in order, treating an
empty `accept` as `["*/*"]`, and returns the first offer equal to the earliest
matching entry. A concrete type never matches a display answer. Entries
compare case-insensitively, and type ranges and parameters match nothing.
A bare string raises `TypeError`.

```python
negotiate(["image/png", "application/json"], ["application/json", "*/*"])  # 0
negotiate(["*/*"], ["application/json"])  # None
```

`State.read(name, accept=...)` uses it to replay a recording, and
`negotiate` in `@marimo-team/marimo-export` follows the same rule.
`marimo_export.negotiate` is the same function.
