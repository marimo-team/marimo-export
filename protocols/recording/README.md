# Notebook recording v1

A recording stores a notebook snapshot at each selected input vector. A book
can replay the cell output and console records in a notebook snapshot. An
application can also request named reads while recording, then retrieve the
stored representations after the host exits.

Start at [`recording.json`](fixtures/report/recording.json). In this fixture the
`weekly` state has `{"days":7}` as its complete input vector. Its
[state document](fixtures/report/states/f494263b7ad79d63a4dabc7e738bbdbb2fb019e82d30a76ad792d77f71fd2f87.json)
contains both cell output and a named read called `total`. The read selected
`/total` from the variable `summary` and accepted `application/json`. Its
media file contains the two UTF-8 bytes [`42`](fixtures/report/media/73475cb40a568e8da8a045ced110137e159f890ac4da883b6b17dc651b3a8049).

## Directory layout

| Member                 | Contents                                                               |
| ---------------------- | ---------------------------------------------------------------------- |
| `recording.json`       | Manifest with provenance, state selection, and a host catalog snapshot |
| `states/<sha256>.json` | State document holding the notebook snapshot and named reads           |
| `media/<sha256>`       | Exact bytes of a representation or referenced file                     |

The manifest and state documents are UTF-8 [JSON](https://www.rfc-editor.org/rfc/rfc8259)
objects in the [portable JSON value domain](../../docs/reference/portable-json.md).
Reject duplicate object keys and unknown fields in the records this
specification defines. JSON inside extension `data` and host event payloads
retains its own schema. Names and host identifiers are nonempty strings.
Compare names, host IDs, and etags by exact string equality. All fields are
required unless explicitly optional.

A blob reference has two fields, `sha256` and `size`. The digest is the
64 lowercase hexadecimal digits of
[SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) (a cryptographic
hash identifying exact file bytes) applied to the exact file bytes. Size is a
nonnegative safe integer counting those bytes. A state document's digest covers
its whitespace and property order. Readers derive physical paths from validated
digests. A named read, logical file, and extension can reference the same bytes.

## Manifest

| Field        | Value                                                                                                                                               |
| ------------ | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `version`    | Integer `1`                                                                                                                                         |
| `provenance` | Object with host notebook ID `notebook_id`, source label `source` (string or null), document identity `document_etag` (string or null), and `rules` |
| `catalog`    | Ordered snapshot of host catalog events                                                                                                             |
| `inputs`     | Map of input name to `"control"` or `"ordinary"`                                                                                                    |
| `states`     | Nonempty array of state entries                                                                                                                     |
| `default`    | One of the manifest's state aliases                                                                                                                 |
| `outputs`    | Cell output selection, either `"all"` or an array of distinct nonempty host cell IDs                                                                |
| `extensions` | Extensions shared across states                                                                                                                     |

`rules` lists the rules sources the recorder applied to every read, in session
order, as source identities. An empty array means the reads used the default
rules. A source identity has two fields: `language`, a lowercase name matching
`[a-z][a-z0-9_+-]{0,31}` such as `python`, and `sha256`, the digest of the
canonical JSON object of the source's fields. A rules digest covers
`language` and `source`. A transform digest covers `call`, `language`, and
`source`. The recording stores no source code. The
[values-only fixture](fixtures/values-only/recording.json) applied one rules
source.

An input name is any nonempty string, such as a host variable name in the
notebook's language. Each state entry has `names` (a nonempty array of
aliases), `inputs` (a complete input vector), and `state` (a blob
reference). Each alias belongs to
exactly one entry. Each input vector contains precisely the keys in the
manifest's `inputs`. Input vectors must be distinct under portable JSON
equality. Object key order has no effect on selection. The fixture has two
aliases for its first input vector, `weekly` and `default-week`. Its other
input vector has the alias `fortnight`.

An authoring tool can expand a matrix by taking the Cartesian product of the
input domains. A recording lists the resulting complete input vectors,
allowing a reader to resolve the same state whether it originated in a matrix
or an explicit state row. A notebook with no inputs has an empty input vector
`{}`.

## Cell output selection

`outputs` identifies the authored cells whose cell output and console items
the recorder retains in each state. Use `"all"` to capture every cell's
cell output and console. Use an array of cell IDs to choose cells explicitly.
Keep the notebook's structural records, including unselected cells, their
executions and variable bindings, for either selection. A selected cell can
produce an empty cell output or have no output item at all.

To interpret an explicit selection, pair each `output` or `console`
item's `execution_id` with its retained `execution` record. That execution
must identify one authored `cell_id` in `outputs`. Reject an item whose
owner is absent, ambiguous, or outside the selection. Each `execution`
record in the state needs a nonempty `id` and a `cell_id` that is a
nonempty cell ID or null. Reject a state with any other execution record,
even one that owns no items. The report fixture
selects `["c2"]`. Its notebook snapshots still describe the slider in `c1`,
and retain the cell output produced by `c2`.

Use `[]` to record named reads and structural records without capturing any
cell output or console items. The
[values-only fixture](fixtures/values-only/recording.json) retains both cells
and the named reads `total`, `doubled`, and `display`, plus the read problem
`missing`. Each named read has independent media and can select any accessible
variable. Preserve inline output data in the host's recorded event shape,
including large media and embedded HTML.

## State document

| Field           | Value                                                   |
| --------------- | ------------------------------------------------------- |
| `notebook`      | Ordered snapshot of host notebook events                |
| `controls`      | Map of control name to its binding in this state        |
| `widgets`       | Widget snapshot or null when a snapshot was unavailable |
| `reads`         | Map of published read name to a named read              |
| `read_problems` | Optional map of published read name to a read problem   |
| `files`         | Map of logical file path to media reference             |
| `extensions`    | Extensions for this state                               |

An event has `kind` (the event name), `data` (the event's JSON object), and
`id` (an opaque stream cursor or null). Each notebook snapshot ends with its
first `ready` event. A `reset` invalidates a snapshot and requires the recorder
to acquire a fresh one. Preserve event order and payloads, including
unfamiliar event kinds.
[Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md)
defines the relationships between cells, executions, cell output, and console
items. A book can use those relationships even when `reads` is empty.

Each control binding has its runtime `object_id` and a `domain` (a JSON
object or null). Bind every manifest input of kind `control` exactly once.
Control object IDs are unique within the state. A consumer resolves a
frontend update through the active state's binding. For example, the report's
`days` control records
`{"kind":"range","start":7,"stop":14,"step":7}`. The manifest's input vectors
determine which states are available.

A widget snapshot carries its `runtime_id`, the `values` object holding
frontend values by object ID, and the `models` array containing runtime model
records. When `values` contains a control's `object_id`, its value must
equal that control's input in the manifest state entry under portable JSON
equality. A control at its constructor value can have an implicit widget
value. The manifest still carries its complete input vector.
Preserve model payloads for the renderer that understands them.

## Reads and media

| Read field    | Value                                                                                                                                                             |
| ------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `variable`    | Name of the notebook variable                                                                                                                                     |
| `variable_id` | Host variable item ID at the time of the read                                                                                                                     |
| `pointer`     | [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) (a slash-separated path into JSON-like values) selecting part of the variable, or `""` for the whole value |
| `transform`   | Optional source identity of the transform applied after the pointer                                                                                               |
| `accept`      | Array of media type preferences in request order                                                                                                                  |
| `accepted`    | The entry of `accept` that produced the answer, or `*/*` when `accept` is empty                                                                                   |
| `revision`    | Object with the binding's `execution_id` and nonnegative integer `update`                                                                                         |
| `media`       | Media reference for the accepted representation                                                                                                                   |

The pointer is at most 4,096 UTF-8 bytes long with at most 64 reference
tokens. Accept at most 32 distinct preferences. A preference can be a
concrete media type or `*/*`. A concrete media type asks for data under the
session's rules. `*/*` and an empty list ask for the notebook's display
form. A read without a transform omits `transform`.

`accepted` records which preference answered. A concrete `accepted` equals
`media.mimetype`. `accepted` of `*/*` marks a display form answer, whose media
can have any type, including `application/json`. In the values-only fixture,
`display` requested `[]` and recorded `text/plain` display form media with
`accepted` of `*/*`. Its `doubled` read applied a transform and recorded
its source identity in `transform`.

A read problem has the same variable, pointer, transform, preferences, and
revision as a successful read. Its `problem` field takes the place of
`accepted` and `media` and carries a nonempty `type` and `title`, a `status`
from the read problem table below, and an optional string `detail`. A read
name may appear in one map per state. A variable absent from the state has
no read entry.

### Read problems

A recorded read problem is a property of the value in that state. A failure of
the setup, such as its sources, determinism, or permissions, fails the
export. The status of a host's problem answer decides which one it is:

| Status        | Kind                                                                                                                                                                 | Recorded                                            |
| ------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------- |
| 404           | The variable is not defined in this state, or the pointer selects nothing                                                                                            | yes                                                 |
| 406           | No accept entry has a representation of the value (including a nested value with no data rule), with `available` and `fix` live                                      | yes                                                 |
| 413           | Every acceptable representation exceeds the size limit                                                                                                               | yes                                                 |
| anything else | Invalid request or source (400), forbidden (403), nondeterministic (409), a raising transform or caller rule, unsupported operation (501), transport or host failure | no, the capture fails and the prior recording stays |

A recorder records a read problem only when the host answered with a problem
object, and keeps the host's `type`, `title`, and `status`. A live problem
can also name the failing `path` and a `fix`. The recorded `detail` keeps
the host's detail and adds `Path: <path>.` and `Fix: <fix>.` for each one
the detail does not already contain. For example, a string read as
`image/png` records the detail
`builtins:str has no representation as image/png. Fix: accept "text/plain".`
A reader rejects a recorded read problem with any other status.

### Replay by media preference

A reader answers a named read with its recorded answer. A caller can also
pass its own media preferences. The reader then negotiates them against the
offers of the recorded answer. A successful read offers its `accepted`
entry. A read problem offers every entry of its `accept`, or `*/*` when
`accept` is empty.

1. Walk the preferences in order. An empty list means `["*/*"]`.
2. A concrete media type matches an equal offer. `*/*` matches only an offer
   of `*/*`. Entries compare case-insensitively. Type ranges such as `image/*`
   and media type parameters match nothing.
3. A matching successful read returns its media. A matching read problem
   replays as that problem, with an empty `available` list.
4. No match is `not-acceptable` (status 406), even for a read that recorded
   a problem. It lists the `accepted` entry of a successful read as
   available. A read problem makes no type available, so its list is empty.

A display form answer never answers a data request. In the values-only fixture,
`display` answers `["*/*"]` and refuses `["text/plain"]` even though its
media is `text/plain`. Its `missing` problem was recorded for
`["application/json", "text/plain"]`, so it replays for either type and
refuses `["*/*"]` with no available type. The `replay` cases in
[`cases.json`](cases.json) pin these outcomes for both readers.

Both readers export this choice as a pure function over a list of offers,
each an `accepted` entry. `negotiate(accept, offers)` returns the index of
the chosen offer, or no index. A server that holds several answers for one
read can pass all their `accepted` entries.

A media reference is a blob reference with a concrete `mimetype` of the
form `type/subtype`. Each part matches `[a-z0-9][a-z0-9!#$&^_.+-]{0,126}`
in full. Omit media type parameters. The optional `width` and `height`
each hold a nonnegative safe integer or null. The bytes use the representation
identified by the [RFC 6838 media type](https://www.rfc-editor.org/rfc/rfc6838),
a standardized `type/subtype` format identifier. Decode the report's `total` as
JSON. A reader of an
[Apache Arrow IPC stream](https://arrow.apache.org/docs/format/Columnar.html#ipc-streaming-format)
(a binary columnar table format) passes the verified bytes to an Arrow stream
decoder.

UTF-8 text media types are `text/*`, JSON and XML types with their `+json`
and `+xml` suffixes, `application/javascript`, and marimo's
`application/vnd.marimo+error`, `application/vnd.marimo+mimebundle`, and
`application/vnd.marimo+traceback`. Other types are bytes. Both readers
export this rule.

A logical path in `files` names a notebook resource, such as
`public/trend.svg`. Look up that path in the current state's `files` and
fetch `media/<sha256>` using the reference there. Each slash-separated path
segment is nonempty and differs from `.` and `..`. Reject paths containing
backslash, colon, question mark, number sign, percent sign, ASCII control
characters, or DEL. This keeps logical paths relative and unescaped.

## Application extensions

Both extension maps use a dotted namespace controlled by the application.
A namespace has at least two dot-separated labels. Each label matches
`[a-z][a-z0-9]*(?:-[a-z0-9]+)*` in full. Each namespace holds a `data` member
containing portable JSON and a `media` map of application names to media
references. The application defines its data schema and its version. A
consumer can read the core notebook snapshot and ignore an unfamiliar
namespace. Verification still includes that namespace's media.

The fixture records a preview under `org.example.report`:

```json
{
  "data": { "version": 1, "title": "7-day report" },
  "media": {
    "preview": {
      "sha256": "ad4d0026c5c322850f2f5d57b868d2d4e248ec0c14c414392b58335d48d899d7",
      "size": 146,
      "mimetype": "image/svg+xml",
      "width": 80,
      "height": 24
    }
  }
}
```

The extension and the notebook's logical file both reference the
[same SVG](fixtures/report/media/ad4d0026c5c322850f2f5d57b868d2d4e248ec0c14c414392b58335d48d899d7).
A document renderer could similarly give a PDF a name in `media` and keep
page or layout metadata in `data`.

## Verification

Validate the manifest, each referenced state document, and the exact size and
digest of each referenced media file. The media closure includes named reads,
logical files, and extension media at both levels. Verification visits the
files reachable through those references. Extra files beside a recording can
belong to the application that serves it. Opening a recording reads the
manifest. Selecting a state reads its state document. Media bytes are read
on access or when verifying the entire recording.

Size fields admit nonnegative safe integers through 9,007,199,254,740,991.
Readers apply configurable byte budgets when opening a manifest, fetching a
state document or media file, and verifying the sum of distinct state
documents and media files. The reference readers default to 16 MiB per
manifest, 64 MiB per member, and 512 MiB for full verification. An application
can raise the relevant budgets to read a larger recording, or lower them to
restrict resource use. The manifest is counted against its own budget.
Repeated references to one stored member count once in the verification total.
Each JSON document accepts at most 100,000 values including object keys and a
maximum nesting depth of 256.

A digest detects changed bytes relative to the manifest supplied by the
publisher. Applications that mount notebook HTML, SVG, or JavaScript choose
the execution authority they grant that content.

The [shared validity table](cases.json) groups rejected mutations under
`cases` and accepted mutations under `valid`. Each starts with the
[report fixture](fixtures/report/). Apply each replacement at the JSON path
in the designated manifest or first state document. When writing a changed
state document back as a test input, update the manifest's reference to its
new bytes so the test exercises the changed field.

The same file pins the media type rules. Each `negotiate` case gives
`accept`, `offers`, and the `chosen` offer index or `null`. Each `text` case
gives a `media_type` and whether it is UTF-8 `text`.
Each `replay` case reads the named `read` of the
[values-only fixture](fixtures/values-only/) with `accept`, or without
preferences when `accept` is `null`. Its `answer` is `media`,
`read-problem`, or `not-acceptable`, and a `read-problem` or `not-acceptable`
case lists the `available` entries.
