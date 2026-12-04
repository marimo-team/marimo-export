---
title: "How marimo-export works"
description: "Follow one recording of the quickstart notebook through HTTP requests, static files on disk, and the browser reader."
aside: false
---

# How marimo-export works

What actually happens between running `marimo-export record` and clicking a button
in a static browser app? This page traces one real recording of the
[quickstart](guide/getting-started) notebook end to end, from the notebook file
and HTTP calls to the verified files on disk and the browser reader.

Both ends stay host-agnostic. Opening a recording needs no notebook server and
no Python runtime in the browser: static web apps use the JavaScript reader, and
Python scripts open the same files with `marimo-export`. On the recording side,
marimo-export talks to the notebook server over
[Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md),
an HTTP protocol. Hosts written in other languages (such as R or JavaScript) can
serve notebooks too, using a registered
[adapter](concepts/hosts-and-adapters#adapters-and-driver-slots) for actions
beyond the core protocol such as changing inputs and reading variables.

Every path, HTTP status, revision, byte count, and hash prefix below comes from
one recording of `report.py` on [marimo](https://marimo.io/) 0.26.0 (except the
second run labeled in Figure 8). That run made 80 HTTP requests, and the figures
highlight key exchanges. In the figures, `B` stands for the notebook's API path,
`/api/marimo/v1/notebooks/nb-nbh8tkby5vbkvbke`.

<FlowMap full />

Each figure carries this rail along its top edge to show which parts are active.
Three names keep one color throughout: <EntityRef e="days">`days`</EntityRef>,
<EntityRef e="summary">`summary`</EntityRef>, and
<EntityRef e="report">`report`</EntityRef>. Hover or focus one to highlight it
across the figure, or click it to lock the highlight while scrolling.

## Choose what to export

<Scrolly>
<ScrollyStep figure="notebook" :state="0" number="1" title="The notebook" caption="The `summary` and `report` cells read `days`. Both rerun when the slider moves.">

### Why start with the notebook's inputs?

A notebook's outputs change whenever its inputs change, so exporting results
starts with naming those inputs. `report.py` has four cells: one imports marimo,
one creates a <EntityRef e="days">`days`</EntityRef> slider, one builds the
<EntityRef e="summary">`summary`</EntityRef> dictionary, and the last renders
the Markdown <EntityRef e="report">`report`</EntityRef>.

Because marimo is reactive, moving <EntityRef e="days">`days`</EntityRef> reruns
both dependent cells and produces a new `summary` and `report`.

</ScrollyStep>
<ScrollyStep figure="notebook" :state="1" number="2" title="The recording plan" caption='The plan resolves to the input vectors `{"days":7}` and `{"days":30}`.'>

### How does the plan pick which states to record?

A [recording plan](reference/recording-plan) writes down the exact input
combinations to capture so every export is repeatable. Each combination is a
[state](concepts/states-and-inputs), and the full set of combinations is the
state space.

Each **state row** assigns inputs by name and resolves to a complete **input
vector** covering every recorded input. <EntityRef s="weekly">`weekly: {}`</EntityRef>
assigns none, so it inherits the **baseline** (the slider's starting value,
`7`). <EntityRef s="monthly">`monthly`</EntityRef> sets
<EntityRef e="days">`days`</EntityRef> to `30`. The row names
<EntityRef s="weekly">`weekly`</EntityRef> and
<EntityRef s="monthly">`monthly`</EntityRef> become the **aliases** an app uses
to select each state.

</ScrollyStep>
<ScrollyStep figure="notebook" :state="2" number="2" title="The recording plan" caption="Both states record `summary` as JSON data and `report` in display form.">

### How do named reads pick values and formats?

Downstream apps need specific values under stable names and in formats they can
parse. Each [named read](concepts/outputs-and-representations) selects one
notebook variable and the **media type** to save it in.

Here <EntityRef e="summary">`summary`</EntityRef> requests `application/json`
for structured data, while <EntityRef e="report">`report`</EntityRef> omits
`accept` to keep its **display form** (the rendering marimo itself shows).
Setting `outputs: []` omits raw cell outputs, leaving the notebook structure and
these two reads.

</ScrollyStep>
</Scrolly>

## Drive a running notebook over HTTP

<Scrolly>
<ScrollyStep figure="host" :state="0" number="3" title="Client and host" caption="The host holds a notebook record. The client holds nothing yet.">

### Who runs the Python code?

marimo already parses, runs, and reruns the notebook. marimo-export leaves
execution to marimo and talks to it over HTTP as a client. That server is a
[host](concepts/hosts-and-adapters). For the quickstart, `marimo-export record`
starts `marimo edit` on a private copy of the notebook folder.

The host models everything as **records** with IDs: notebooks, cells, runs, and
a `host` record listing supported operations. A newly connected client starts
empty.

</ScrollyStep>
<ScrollyStep figure="host" :state="1" number="3" title="Client and host" caption="The stream delivers the notebook record, then `ready`. The client now holds a copy.">

### How does the client stay in sync without polling?

The client opens a
[server-sent event](https://html.spec.whatwg.org/multipage/server-sent-events.html)
(SSE) stream, a long-lived HTTP response where each record arrives whole in one
event.

The request lists the record kinds to watch, here `host`, `project`, and
`notebook`. Every stream opens with the host's current records of those kinds
and ends that initial batch with a `ready` event carrying empty data and a
**cursor** (`c6b4ea6f-2`) marking that point in the stream.

</ScrollyStep>
<ScrollyStep figure="host" :state="2" number="3" title="Client and host" caption="The host accepts the command with `202`. A stream of `runtime` records reports the runtime `ready`.">

### How do commands and results travel?

Starting a runtime or executing cells takes time, so commands go out as HTTP
requests and outcomes come back over SSE. Here `PUT B/runtime` asks the host to
start the notebook runtime. The host replies `202` with a runtime record in
state `starting`.

On `GET B/events?kinds=runtime`, the runtime record arrives in state `ready`
with `marimo_version` `0.26.0`.

</ScrollyStep>
<ScrollyStep figure="host" :state="3" number="4" title="A run settles" caption="Run `run-3zhafeftg0n2nb7v` completes with outcome `succeeded`.">

### How does the client know every cell has finished?

Before reading any value, the client runs all four cells with
`POST B/runtime/runs`, sending each cell's **etag** (the version token of the
cell code being run). The host answers `202` with run `run-3zhafeftg0n2nb7v` in
state `queued`.

A stream opened beforehand with `GET B/events?kinds=run` reports the run moving
through `queued`, `running`, and `completed` with outcome `succeeded`. Every
runtime command sends a unique `Idempotency-Key` header reused on retries, and
run events echo it as `request_id` so the client matches each outcome to its
command.

</ScrollyStep>
<ScrollyStep figure="host" :state="4" number="5" title="Variable records" caption="Each card shows a variable's name. Its badge shows an execution id prefix and an update count.">

### How does a read pin down one exact value?

Because a variable can recompute several times during recording, the host tracks
each variable with an ID, a name, and a **revision** (the execution that
produced it plus an update count).

After the initial run, <EntityRef e="summary">`summary`</EntityRef> sits at
execution `e282c062`, update `0`. marimo-export binds every read to its revision
and verifies that nothing changed before saving the state.

</ScrollyStep>
</Scrolly>

## Record the `weekly` state

<Scrolly>
<ScrollyStep figure="weekly" :state="0" number="6" title="The weekly state" caption="`weekly` resolves to the baseline. The recorder sends no write.">

### Why does `weekly` send no input write?

To fill in omitted inputs, the recorder inspects the notebook's starting values
first. It spots <EntityRef e="days">`days`</EntityRef> among the variables,
identifies it as a [control](concepts/states-and-inputs#controls-and-ordinary-inputs)
(a marimo UI element), and reads <EntityRef e="days" s="weekly">`days.value`</EntityRef>
as JSON to get `7`.

That starting value is the baseline. Since <EntityRef s="weekly">`weekly`</EntityRef>
sets no inputs, its input vector resolves to
<EntityRef e="days" s="weekly">`{"days":7}`</EntityRef>, and the recorder leaves
the slider untouched.

</ScrollyStep>
<ScrollyStep figure="weekly" :state="1" number="6" title="The weekly state" caption="The stream delivers 21 events. The recorder keeps 17 records, ending at cursor `c6b4ea6f-101`.">

### Why take a snapshot before reading values?

Every read in a state must come from the same notebook state. The recorder takes
a [notebook snapshot](concepts/recordings#what-is-in-the-manifest-and-state-documents)
from one stream of current records. The stream sends 21 events: four belong to
the two scratch runs that checked the slider and are filtered out, leaving 17
records (the notebook, four cells, the document, the runtime, the run, four
executions, four variables, and the closing `ready` at cursor `c6b4ea6f-101`).

The variable revisions in this snapshot act as the baseline check for the reads
that follow.

</ScrollyStep>
<ScrollyStep figure="weekly" :state="2" number="6" title="The weekly state" caption="The reads decode to 32 bytes of JSON and 172 bytes of rendered Markdown.">

### Where do Python values turn into bytes?

Live Python objects stay inside the notebook runtime, so the client sends a
small Python program to `B/runtime/execute` for each named read. The host
replies `202` with a queued scratch execution that runs alongside the notebook's
variables and emits its result as an `output` event.

<EntityRef e="summary">`summary`</EntityRef> returns a 282-byte JSON envelope
that decodes to 32 bytes of `application/json`, and
<EntityRef e="report">`report`</EntityRef> returns 172 bytes of `text/markdown`
(marimo's display form). The client matches each output to its scratch execution
and checks the variable's ID and revision on the stream against the snapshot.

</ScrollyStep>
<ScrollyStep figure="weekly" :state="3" number="6" title="The weekly state" caption="The 17 records kept match the snapshot. The `weekly` state document is staged.">

### How does the recorder know nothing changed mid-read?

If a variable changed while reads were running, one state could mix values from
two runs. After finishing the reads, the recorder streams the notebook's records
again. This stream sends 25 events because each named read added a scratch run
and execution. Filtering those out leaves the same 17 records matching the first
snapshot, with a new `ready` cursor (`c6b4ea6f-137`).

With consistency confirmed, the recorder stages the 7,077-byte **state
document** for <EntityRef s="weekly">`weekly`</EntityRef>, whose SHA-256 digest
starts with `3660c7f1c3b0`.

</ScrollyStep>
</Scrolly>

## Move the slider and record `monthly`

<Scrolly>
<ScrollyStep figure="monthly" :state="0" number="7" title="The monthly state" caption="The editor accepts the write of 30 once the request carries the editor page's token.">

### How does marimo-export move the slider to 30?

Recording <EntityRef s="monthly">`monthly`</EntityRef> requires setting
<EntityRef e="days">`days`</EntityRef> to `30`. Host Protocol v1 covers
runtimes, runs, and documents, while writing a widget is host-specific. Once the
built-in adapter recognizes a marimo host, it binds a **driver** for widget
writes.

That driver posts `30` to marimo's editor endpoint. The first request gets `401`
because the endpoint expects the editor page's server token. The driver fetches
the token with `GET /`, repeats the POST, and gets `200` with
`{"success":true}`.

</ScrollyStep>
<ScrollyStep figure="monthly" :state="1" number="7" title="The monthly state" caption="`days` reads 30 at update 1. `summary` and `report` come from new executions.">

### How does the recorder wait for reactive cells to finish?

Moving a control triggers an asynchronous reactive run (origin `runtime`). To
wait until it settles, the driver queues a scratch run of `pass` right behind it
and follows that run to `completed`.

The updated variable records confirm the transition:
<EntityRef e="days">`days`</EntityRef> keeps its execution, advances to update
`1`, and holds `30`, while <EntityRef e="summary">`summary`</EntityRef> and
<EntityRef e="report">`report`</EntityRef> come from new executions (`48cb3e95`
and `4e478913`), each at update `0`.

</ScrollyStep>
<ScrollyStep figure="monthly" :state="2" number="7" title="The monthly state" caption="The `monthly` state document is staged with reads bound to the new revisions.">

### How is the second state captured?

The same snapshot, read, and recheck cycle repeats at the new revisions. The two
streams deliver 30 and 34 events, and filtering keeps 18 records from each (the
extra record is marimo's reactive run).

<EntityRef e="summary">`summary`</EntityRef> decodes to 34 bytes and
<EntityRef e="report">`report`</EntityRef> renders to 175 bytes. The staged
state document for <EntityRef s="monthly">`monthly`</EntityRef> is 7,489 bytes,
with SHA-256 prefix `20cf08b9d5d3`.

</ScrollyStep>
<ScrollyStep figure="monthly" :state="3" number="8" title="After the last state" caption="The quickstart CLI skips restoration and closes its private copy. With `restore=True`, the recorder writes 7 back.">

### What happens to your original notebook file?

It never changes. `marimo-export record` ran an
[owned host](concepts/hosts-and-adapters#owned-hosts-vs-borrowed-hosts) on a
private copy of your folder with `restore=False`, closed both on exit, and
reported `restoration: skipped`, leaving your authored `report.py` untouched.

When calling `record()` directly with its default `restore=True`, the recorder
[restores](reference/recorder#restoring-inputs) every control it changed. A
second run on a live private copy wrote `30`, wrote `7` back, and reported
`restored`. On a **borrowed host** owned by another process such as an open
editor, restoration reports `conflict` if someone edited the control in the
meantime.

</ScrollyStep>
</Scrolly>

## Turn Python values into portable bytes

<Scrolly>
<ScrollyStep figure="encoding" :state="0" number="9" title="Encoding and decoding" caption="Each request runs as a scratch execution in the notebook's runtime.">

### Why run the read program inside the runtime?

A notebook variable can be a dataframe, figure, or custom Python class that only
the notebook's environment knows how to inspect. marimo-export sends a
[read program](reference/read-program) into the runtime naming the variable,
accepted media types, and any transform or rules.

That program runs as a scratch execution belonging to no cell, copies the
notebook's globals, and looks up <EntityRef e="summary">`summary`</EntityRef> by
name.

</ScrollyStep>
<ScrollyStep figure="encoding" :state="1" number="9" title="Encoding and decoding" caption="The dictionary leaves the runtime as 32 bytes of `application/json`.">

### How do data reads encode values?

When `accept` lists concrete media types such as `application/json`, the read
program applies any [transform](reference/python/values#transform) and calls
[`represent()`](reference/python/values#represent) to encode the value into the
first type it supports.

Plain dictionaries, numbers, and strings encode directly to JSON, turning
<EntityRef e="summary">`summary`</EntityRef> into 32 bytes wrapped in an
envelope with its SHA-256 digest. [Rules](reference/python/values#rules) convert
richer types such as dataclasses, NumPy arrays, and Polars dataframes, checking
your supplied rules before `DEFAULT_RULES`.

</ScrollyStep>
<ScrollyStep figure="encoding" :state="2" number="9" title="Encoding and decoding" caption="marimo renders `report` as 172 bytes of `text/markdown`, recorded under `*/*`.">

### How do display reads keep the notebook's rendering?

Leaving `accept` empty on <EntityRef e="report">`report`</EntityRef> requests
display form. The read program returns the live Markdown object as its final
expression, and marimo formats it the same way it formats a cell output.

The state document records three separate fields: the request (`accept: []`),
the matched preference (`*/*`), and the media type marimo produced
(`text/markdown`). marimo tags its Markdown output as `text/markdown`, and those
172 bytes hold the rendered HTML.

</ScrollyStep>
<ScrollyStep figure="encoding" :state="3" number="9" title="Encoding and decoding" caption="`json()` and `text()` decode the bytes the runtime encoded.">

### How do apps decode the bytes later?

Because every media file carries its verified bytes and media type, each
consumer decodes it with native libraries. Reading a value returns a
[`MediaValue`](reference/browser-api#state-mediavalue-and-extensionhandle).

Call `json()` to parse JSON, `text()` to decode UTF-8 text, or read `bytes`
directly and pass them to a decoder such as an
[Apache Arrow library](guide/browser-applications#decode-tables-charts-and-images).

</ScrollyStep>
</Scrolly>

## Verify files before publishing

<Scrolly>
<ScrollyStep figure="recording" :state="0" number="10" title="The recording" caption="Two state documents and four media files wait in the staging directory.">

### Why name files by their SHA-256 hash?

Naming every file by the
[SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) cryptographic digest
of its exact bytes stores identical payloads once and exposes any corrupted or
altered byte.

As each state finishes, the recorder writes its state document and media files
into a staging folder beside the destination. Identical reads share one media
file. Here all four reads differ, so the [recording](concepts/recordings) holds
four media files and two state documents.

</ScrollyStep>
<ScrollyStep figure="recording" :state="1" number="10" title="The recording" caption="`recording.json` references both state documents by digest and size.">

### What role does `recording.json` play?

The **manifest** (`recording.json`) is written last and gives every reader a
single entry point. It maps aliases and input vectors to state documents by
digest and byte size, and names <EntityRef s="weekly">`weekly`</EntityRef> as
the default.

Each state document references its media files the same way, so starting from
`recording.json` a reader can reach and verify every byte in the recording.

</ScrollyStep>
<ScrollyStep figure="recording" :state="2" number="10" title="The recording" caption="The manifest validates, six referenced files verify, and seven files are installed at `dist/report`.">

### What if a capture fails halfway through?

Any existing recording at `dist/report` stays intact. Before publishing, the
recorder opens the staged folder, validates the 981-byte manifest, and
[verifies](concepts/integrity-and-trust) the two state documents and four media
files against their recorded sizes and digests. Following manifest order
(<EntityRef s="monthly">`monthly`</EntityRef> first), it checks each state
document and its media before moving to the next.

Only after every check passes does it install all seven files at `dist/report`
and shut down the owned host.

</ScrollyStep>
</Scrolly>

## Open the recording in a browser

<Scrolly>
<ScrollyStep figure="reader" :state="0" number="11" title="The browser reader" caption="One request returns the 981-byte manifest.">

### What loads when the page opens?

Only `recording.json`. With the directory hosted on any static server,
`openRecording()` in
[`@marimo-team/marimo-export`](reference/browser-api) fetches and validates the
981-byte manifest and downloads nothing else. It learns that
<EntityRef s="weekly">`weekly`</EntityRef> is the default and sees both states'
aliases and input vectors.

</ScrollyStep>
<ScrollyStep figure="reader" :state="1" number="11" title="The browser reader" caption="The `monthly` state document matches the manifest's size and digest.">

### What happens when the user picks a state?

Calling <EntityRef s="monthly">`recording.state("monthly")`</EntityRef> looks up
the alias in the manifest, fetches only that state document, and verifies its
byte length and SHA-256 digest with
[Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto), the
browser cryptography API (available on HTTPS and `localhost`).

Looking up by input vector with
<EntityRef e="days" s="monthly">`recording.state({ days: 30 })`</EntityRef>
resolves to the exact same file. In this run that call issued a second GET for
it.

</ScrollyStep>
<ScrollyStep figure="reader" :state="2" number="11" title="The browser reader" caption="Each read fetches one verified media file. Decoding stays in the browser.">

### How does the page get each value?

Calling <EntityRef e="summary" s="monthly">`monthly.read("summary")`</EntityRef>
fetches one media file and verifies its length and SHA-256 digest before
decoding. In memory, `json()` parses those 34 bytes into
<EntityRef e="summary" s="monthly">`{"days":30,"label":"Last 30 days"}`</EntityRef>,
and `text()` decodes <EntityRef e="report">`report`</EntityRef> into its
rendered HTML.

Your app controls rendering. The quickstart viewer displays
<EntityRef e="summary">`summary`</EntityRef> as text and inserts
<EntityRef e="report">`report`</EntityRef> as HTML.

</ScrollyStep>
</Scrolly>

## Try the recorded app

The app below reads the quickstart recording built with these docs, with no
Python process running. Each button loads one state by alias and reads
<EntityRef e="summary">`summary`</EntityRef> and
<EntityRef e="report">`report`</EntityRef> from static files.

<StaticApp example="quickstart" />

Next: define your own states and outputs in
[Choose states and cell outputs](guide/choose-states).
