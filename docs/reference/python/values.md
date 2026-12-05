---
title: "Values, transforms, and rules"
description: "Contracts for marimo_export.values: ReadSpec, ValueSelector, represent, Size, Rules, RuleSet, Transform, Representation, and media negotiation."
---

# Values, transforms, and rules

`marimo_export.values` defines read requests, resolves selectors against Python namespaces, and encodes Python values as data or display media. The module imports only the Python standard library, so hosts can load it where `marimo-export` is not installed (such as a [Pyodide](https://pyodide.org/en/stable/) worker running Python in WebAssembly).

```python
from marimo_export.values import Size, ValueSelector, represent

figure = ValueSelector("report.figure").resolve(globals())
pdf = represent(figure, ["application/pdf", "image/svg+xml"], size=Size(251.3))
assert pdf.media_type == "application/pdf"

rows = represent(ValueSelector("daily").resolve(globals()), ["application/json"])
```

## `ReadSpec`

```python
@dataclass(frozen=True, slots=True)
class ReadSpec:
    variable: str
    pointer: str = ""
    transform: Transform | None = None
    accept: tuple[str, ...] = ()
    size: Size | None = None
```

Describes one read for `marimo_export.read()`, `RecordingPlan`, or `record()`.

- `variable`: Nonempty bound variable name.
- `pointer` (default: `""`): Optional [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) (a `/`-delimited path into a nested value, up to `MAX_SELECTOR_STEPS` = 64 tokens and `MAX_SELECTOR_BYTES` = 4,096 UTF-8 bytes). Empty selects the whole variable.
- `transform` (default: `None`): Optional [`Transform`](#transform) applied after `pointer`.
- `accept` (default: `()`): Iterable of media types in preference order, normalized via [`normalize_accept()`](#normalize-accept) into a `tuple[str, ...]`. Empty or `*/*` asks for display form.
- `size` (default: `None`): Optional [`Size`](#size) in points for rendering figures or charts.

**Errors**: Raises `ValueError` for an empty `variable`, malformed or oversized `pointer`, or invalid `accept`. Raises `TypeError` for non-`Transform`, non-`Size`, or bare-string `accept`.

## `ValueSelector`

```python
ValueSelector(source: str) -> ValueSelector
selector.resolve(namespace: Mapping[str, object]) -> object
```

Parses an ASCII-identifier root followed by attribute and item steps into a frozen record with `.source`, `.root`, and `.path` (`tuple[SelectorStep, ...]`, where `SelectorStep(kind, key)` has `kind` `"attribute"` or `"item"`).

| Syntax            | Step                                              |
| ----------------- | ------------------------------------------------- |
| `report`          | Root: ASCII identifier                            |
| `.summary`        | Attribute: ASCII identifier not starting with `_` |
| `[0]`             | Item: canonical integer `0` through `2**53 - 1`   |
| `["total value"]` | Item: JSON string                                 |

- Limits: No surrounding whitespace, well-formed Unicode, at most `MAX_SELECTOR_BYTES` (4,096) UTF-8 bytes and `MAX_SELECTOR_STEPS` (64) steps. Violations raise `SelectorError` (a `ValueError`).
- `resolve(namespace)`: Reads `root` from `namespace`, then applies each step (for `"attribute"`, mapping keys take precedence over object attributes). Stepping through `None` returns `None`. Missing roots or unavailable steps raise `LookupError`.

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

Encodes `value` into the first media type in `accept` that it supports. A concrete media type requests data, while `*/*` or an empty `accept` requests display form.

- `value`: Any Python object.
- `accept`: Ordered media types (normalized via `normalize_accept()`).
- `rules` (default: `()`): `Rules` or `RuleSet` objects applied ahead of `DEFAULT_RULES` (later entries win for the same class).
- `scale` (default: `2.0`): Pixel density multiplier for rendered PNGs and rasterized matplotlib artists inside PDF or SVG.
- `size` (default: `None`): Optional [`Size`](#size) for matplotlib figures and [Vega-Lite](https://vega.github.io/vega-lite/) (declarative JSON chart grammar) charts.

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

| Accepted type                         | Resolution order                                                                                                    |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `application/json`                    | Media rules, then [JSON data](#json-data) via data rules (display methods such as `_repr_json_()` stay unused)      |
| `application/vnd.apache.arrow.stream` | Media rules for tables, then [records as Arrow](#records-as-arrow), after renderers and display methods             |
| `text/plain`, `text/markdown`         | UTF-8 text of a `str` via default media rule, then display methods                                                  |
| `application/octet-stream`            | Bytes of `bytes`, `bytearray`, or `memoryview` via default media rule                                               |
| Other concrete type                   | Media rules, then matplotlib and Vega-Lite renderers, then display methods                                          |
| `*/*` or empty `accept`               | Display form: matplotlib PNG, marimo `_mime_()`, `_repr_mimebundle_()` or `_repr_*_()`, or `text/plain` of `repr()` |

Built-in renderer and display support:

| Value                                                                                          | Supported concrete media types                                                                                                                   |
| ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| Matplotlib figure or artist (renders whole figure)                                             | `application/pdf`, `image/svg+xml`, `image/png` (PDF embeds TrueType fonts, omits timestamps, uses constant SVG IDs)                             |
| Altair chart or Vega-Lite spec (`$schema` under `https://vega.github.io/schema/vega-lite/`)    | `application/pdf`, `image/svg+xml`, `image/png` with `vl-convert-python` (note: PDF font numbering in `vl-convert-python` can vary between runs) |
| `_repr_mimebundle_()` (passes `include`/`exclude` if accepted)                                 | Types returned in bundle                                                                                                                         |
| [IPython `_repr_*_()`](https://ipython.readthedocs.io/en/stable/config/integrating.html)       | PNG, JPEG, SVG, PDF, HTML, Markdown, LaTeX (JSON only for `*/*`)                                                                                 |
| marimo [`_mime_()`](https://docs.marimo.io/guides/integrating_with_marimo/displaying_objects/) | Type returned by `_mime_()`                                                                                                                      |
| Polars, pandas, or PyArrow table                                                               | `application/vnd.apache.arrow.stream`                                                                                                            |
| NumPy array                                                                                    | `application/x-npy`                                                                                                                              |

Display methods are looked up on `type(value)` like Python special methods. A raising display method leaves its types unavailable and lets `represent()` try the next accepted type.

**Errors**: Raises `RepresentationError` (a `ValueError`) when no accepted type succeeds. Attributes on the exception: `reasons` (per-attempt failure sentences), `path` (JSON Pointer of first failing item), `value_type` (`"module:QualName"`), `accept`, `available` (concrete types offered plus `*/*`), and `fix` (concrete `accept`, `rules.data(...)`, `rules.media(...)`, or transform suggestion). Subclasses:

- `RepresentationDependencyError`: An accepted type requires a missing renderer package (such as `vl-convert-python`).
- `RepresentationRenderError`: A renderer or display method raised an exception.
- `RepresentationTooLarge`: JSON conversion exceeded `MAX_JSON_VALUES` (100,000) and no later accepted type succeeded.
- `RepresentationRuleError`: A supplied rule raised (including `ImportError`) or returned invalid media. Raised immediately without trying later `accept` entries (even `*/*`), with `fix = None` and source file and line in the message.

### `Size`

```python
Size(width: float | None = None, height: float | None = None) -> Size
```

Display size in points (1/72 inch, for example `Size(251.3)` or `Size(height=113.4)`).

- Each length must be a finite number between `1` and `MAX_SIZE_POINTS` (`3600`, 50 inches). Out-of-range values raise `ValueError`. Non-numbers or omitting both `width` and `height` raise `TypeError`.
- Matplotlib figures draw a copy at the requested size (keeping layout engine or applying tight layout with zero padding, preserving aspect ratio when one dimension is omitted, and leaving the notebook's figure unchanged). Uncopyable figures draw at their own size.
- Single or layered Vega-Lite charts set `autosize: "fit"` and keep their own opposite dimension when only one is given. Compound charts and display methods ignore `size`.

### JSON data

`application/json` converts values recursively through data rules. `DEFAULT_RULES` handles:

| Value                                             | JSON                                                                                                 |
| ------------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `None`, `bool`, `str`, mappings with `str` keys   | Same JSON value                                                                                      |
| `list`, `tuple`                                   | Arrays                                                                                               |
| Dataclass, attrs, Pydantic v2 model               | Objects keyed by field name                                                                          |
| `set`, `frozenset`                                | Arrays sorted in [set order](#set-order)                                                             |
| `int`, finite `float`, in-range `Decimal`         | Numbers (large integers write exact decimal digits, use a lossless JSON parser in JS for 64-bit IDs) |
| `NaN`, pandas/NumPy `NaT`                         | `null`                                                                                               |
| `date`, `datetime`, `time`                        | ISO 8601 text (datetimes keep wall time and offset)                                                  |
| `timedelta`                                       | Seconds                                                                                              |
| `UUID`, `pathlib.PurePath`                        | Hyphenated string / POSIX path string                                                                |
| `Enum`                                            | Member `.value`                                                                                      |
| NumPy scalar or array                             | Items (datetimes read in microseconds)                                                               |
| pandas, Polars, or PyArrow table (unique columns) | Array of row objects keyed by column                                                                 |
| pandas/Polars Series, PyArrow Array               | Array of items                                                                                       |

Limits: Every value and object key counts toward `MAX_JSON_VALUES` (100,000), and nesting caps at 256 levels. Oversized tables fail before reading items so fallback lists like `["application/json", "application/vnd.apache.arrow.stream"]` switch cleanly to Arrow. Infinite numbers, non-string mapping keys, reference cycles, and objects without a data rule fail with the item's JSON Pointer in `path`.

### Set order

Because Python sets are unordered, conversions sort converted members deterministically so equal sets emit identical bytes independent of Python's hash seed:

1. `null`
2. `false`, then `true`
3. Numbers by numeric value (ties such as `1` and `1.0` break by JSON text)
4. Strings by Unicode code point
5. Arrays element by element (shorter prefix first)
6. Objects by canonical JSON text (sorted keys)

Remaining ties break by each member's JSON text. In Arrow conversions, preserved dates, times, durations, decimals, and bytes follow objects ordered by type name then text.

### Records as Arrow

A list of mappings (or values whose data rules return mappings) converts to an [Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format) (a binary columnar table format). Polars writes the stream if already loaded, otherwise PyArrow writes the matching schema.

Every row must share the same keys, and each column must hold one type (with `null` allowed in any row). Mismatches fail with row index, key, and JSON Pointer path (such as `/2/score` or `/0/a/1`).

| Python value (without a supplied data rule)     | Arrow column type                          |
| ----------------------------------------------- | ------------------------------------------ |
| `int` (signed 64-bit)                           | `int64`                                    |
| `float`                                         | `double`                                   |
| `str`                                           | `large_string`                             |
| `date`                                          | `date32`                                   |
| `datetime` (naive / aware)                      | `timestamp` in microseconds (aware in UTC) |
| `time` (naive)                                  | `time64` in nanoseconds                    |
| `timedelta`                                     | `duration` in microseconds                 |
| `Decimal` (up to 38 digits at max column scale) | `decimal128(38, s)`                        |
| `bytes`, `bytearray`, `memoryview`              | `large_binary`                             |
| Nested mappings and lists                       | `struct` and `large_list`                  |

Other types follow [JSON data](#json-data) rules. Mixing naive and aware datetimes, integers outside signed 64-bit range, timezone-aware `time`, or NaN/infinite/overflowing `Decimal` values fail with the failing row and key.

## Rules

```python
from marimo_export.values import RuleSet, represent

rules = RuleSet()
rules.data("shop.models:Owner", lambda owner: {"name": owner.name})
rules.media(dict, "application/vnd.example.totals+json", lambda totals: {"sum": sum(totals.values())})

represent(account, ["application/json"], rules=[rules])
```

- `rules.data(type, fn)`: Converts values of `type` at any depth during JSON or Arrow conversion. Data rules apply to all types except `None`, `bool`, `int`, `float`, `str`, `dict`, `list`, and `tuple`.
- `rules.media(type, media_type, fn)`: Converts the root value into `media_type` (returning `bytes`, plain data for JSON / `+json` types, or `str` for other text types).
- Return `NotImplemented` from any rule to defer to the next matching rule.
- `type` is a Python class or lazy `"module:QualName"` key (matched only once its module is in `sys.modules`, never imported). Notebook-defined classes use `"__main__:ClassName"` in a marimo kernel.
- Precedence: supplied rules run ahead of `DEFAULT_RULES`, nearest class in MRO wins, and later rules win on the same class.
- Errors: a supplied rule that raises or returns invalid media raises `RepresentationRuleError` immediately. A raising `DEFAULT_RULES` rule leaves that media type unavailable and tries the next `accept` entry.

### `Rules`

```python
Rules(source: str, language: str = "python", *, filename: str = "<rules>")
Rules.from_file(path: str | os.PathLike[str]) -> Rules
```

Holds Python source defining `register(rules: RuleSet)` so host reads can execute rules in a fresh private namespace. Host reads carry rules as source, so pass `Rules` to `read()` and `record()`, and keep a `RuleSet` of in-process callables for `represent()`. `rules.sha256` is the SHA-256 of the canonical JSON of `language` and `source`. Source that fails to load or a raising `register()` raises `ValueError` naming file and line.

```python
# rules.py
def register(rules):
    rules.data("shop.models:Owner", lambda owner: {"name": owner.name})
```

### `Transform`

```python
Transform(
    source: str,
    call: str | None = None,
    language: str = "python",
    *,
    filename: str = "<transform>",
)
Transform.from_file(path: str | os.PathLike[str], call: str | None = None) -> Transform
```

Deterministic Python source applied after `pointer` in a fresh private namespace on each read. With `call`, invokes that named function (for example `Transform.from_file("views.py", "latest")`). Without `call`, `source` is a single expression evaluating to a callable (for example `Transform("lambda orders: orders[-5:]")`). `transform.sha256` hashes the canonical JSON of `language`, `source`, and `call` (independent of `filename`).

Transforms and rules receive live notebook objects and must leave them unchanged. A transform that sorts a list in place changes the notebook's variable without a new revision, and on a borrowed host the author's session keeps the change. Return a new value such as `sorted(rows)`. The [scratch value reader](host-client#built-in-marimoadapter) runs every read carrying a transform or supplied rules twice in fresh namespaces and raises `nondeterministic` (409) when the two runs give different bytes, or when two slices of one large representation disagree.

### `Representation`

```python
@dataclass(frozen=True, slots=True)
class Representation:
    media_type: str
    data: bytes
    width: int | None = None
    height: int | None = None
```

- `media_type`: Concrete lowercase `type/subtype` media type (malformed strings raise `ValueError`).
- `data`: Encoded `bytes` (UTF-8 for text types). Non-`bytes` raises `TypeError`.
- `width`, `height`: Optional positive integer display dimensions in CSS pixels (non-positive or non-int raises `ValueError`). Matplotlib PNGs report 100 CSS pixels per inch, Vega-Lite PNGs report chart dimensions, and IPython metadata widths/heights scale proportionally. PDF and SVG leave both `None`.

## `normalize_accept()`

```python
normalize_accept(accept: Iterable[str]) -> tuple[str, ...]
```

Lowercases and validates `accept` in preference order. Each entry must be a concrete `type/subtype` without parameters or `*/*`. Empty input returns `()` (display form). Allows at most `MAX_ACCEPTED_MEDIA_TYPES` (`32`) unique entries. Raises `TypeError` for a bare `str` and `ValueError` for duplicates, invalid syntax, or more than 32 entries.

## `is_text()`

```python
is_text(media_type: str) -> bool
```

Returns `True` when `media_type` is UTF-8 text: `text/*`, JSON and XML types (including `+json` and `+xml` suffixes), `application/javascript`, and marimo's error, mimebundle, and traceback types. Re-exported at top-level `marimo_export.is_text` and mirrored by `isTextMediaType` in `@marimo-team/marimo-export`.

## `negotiate()`

```python
negotiate(accept: Iterable[str], offers: Sequence[str]) -> int | None
```

Returns the index of the first entry in `offers` matching the earliest preference in `accept`, or `None`. Empty `accept` acts as `["*/*"]`. Concrete media types never match `*/*`, comparisons are case-insensitive, and type ranges or parameters never match. Raises `TypeError` for a bare `str`.

```python
negotiate(["image/png", "application/json"], ["application/json", "*/*"])  # 0
negotiate(["*/*"], ["application/json"])  # None
```

Used by `State.read(name, accept=...)` in Python and mirrored by `negotiate` in `@marimo-team/marimo-export`.
