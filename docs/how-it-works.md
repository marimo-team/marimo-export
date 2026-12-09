---
title: "How marimo-export works"
description: "How marimo-export exports chosen states of a notebook into verified static files that Python and browser apps can open with no running host."
aside: false
---

# How marimo-export works

You compute results in a notebook and want to reuse and present them elsewhere: in a static website, a report, a dashboard, or another program. marimo-export exports those results in the formats each consumer needs and keeps them host-agnostic. Some consumers need structured data such as JSON or an Arrow table. Others need the rendered view the notebook itself shows, such as Markdown or HTML.

Host-agnostic applies to both ends. Opening an export needs no notebook server, and in the browser it needs no Python runtime either: a static app reads the exported files with the JavaScript reader, and a Python script reads the same files with the Python package. On the producing side, marimo-export talks to the notebook server over [Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md), an HTTP protocol. A host written in another language, such as R or JavaScript, can serve notebooks to marimo-export, with a registered [adapter](concepts/hosts-and-adapters#adapters-and-driver-slots) supplying capabilities beyond the core protocol such as changing inputs and reading variables.

This example follows one recording of the [quickstart](guide/getting-started) notebook on a [marimo](https://marimo.io/) 0.26.0 host. That run made 80 HTTP requests, and the figures show selected exchanges from it. Every path, status, revision, byte count, and digest prefix in them comes from that run and its recording, apart from the second run that Figure 8 labels. In the figures, `B` stands for the notebook's API path, `/api/marimo/v1/notebooks/nb-nbh8tkby5vbkvbke`.

<FlowMap full />

Every figure carries this map as a rail along its top edge, marking the parts each step involves. Three names keep one color in every figure: <EntityRef e="days">`days`</EntityRef>, <EntityRef e="summary">`summary`</EntityRef>, and <EntityRef e="report">`report`</EntityRef>. Point at one, or move keyboard focus to it, to highlight it wherever it appears on screen. Select it to keep it highlighted while you scroll.

## Choose what to export

<Scrolly>
<ScrollyStep figure="notebook" :state="0" number="1" title="The notebook" caption="The `summary` and `report` cells read `days`. Both rerun when the slider moves.">

### A notebook's results depend on its inputs

A notebook produces different results for different inputs, so exporting "the results" starts with the inputs a notebook reads. `report.py` has four cells: the first imports marimo, the second creates a <EntityRef e="days">`days`</EntityRef> slider, the third builds a <EntityRef e="summary">`summary`</EntityRef> dictionary from it, and the last renders a Markdown <EntityRef e="report">`report`</EntityRef> from both.

marimo is reactive, so moving <EntityRef e="days">`days`</EntityRef> reruns the cells that read it and produces a new `summary` and `report`.

</ScrollyStep>
<ScrollyStep figure="notebook" :state="1" number="2" title="The recording plan" caption='The plan resolves to the input vectors `{"days":7}` and `{"days":30}`.'>

### A recording plan lists the input values to export

To export results unambiguously, you have to say which input values you mean. One named set of input values is a [state](concepts/states-and-inputs), and the set of states to record is the state space. A [recording plan](reference/recording-plan) writes that choice down in a file, along with what to keep from each state, so the export is repeatable and reviewable.

Each **state row** assigns inputs by name and resolves to a complete **input vector** with one value for every input. <EntityRef s="weekly">`weekly: {}`</EntityRef> assigns none, so it inherits the **baseline**, the value the slider holds before the recorder changes anything. <EntityRef s="monthly">`monthly`</EntityRef> sets <EntityRef e="days">`days`</EntityRef> to 30. The row names <EntityRef s="weekly">`weekly`</EntityRef> and <EntityRef s="monthly">`monthly`</EntityRef> become the **aliases** an app uses to select each state later.

</ScrollyStep>
<ScrollyStep figure="notebook" :state="2" number="2" title="The recording plan" caption="Both states record `summary` as JSON data and `report` in display form.">

### Named reads pick each value and its format

The app that presents results later needs specific values by a stable name, in a format it can decode. A [named read](concepts/outputs-and-representations) picks one notebook variable and the **media type** to keep it in.

Here, <EntityRef e="summary">`summary`</EntityRef> asks for `application/json` to keep structured data, while <EntityRef e="report">`report`</EntityRef> omits `accept` to ask for the **display form**, the rendering the notebook itself would show. Setting `outputs: []` omits cell outputs, so each state keeps the notebook's structure and these two reads.

</ScrollyStep>
</Scrolly>

## marimo-export drives a running notebook over HTTP

<Scrolly>
<ScrollyStep figure="host" :state="0" number="3" title="Client and host" caption="The host holds a notebook record. The client holds nothing yet.">

### marimo runs the notebook as a host

marimo already parses, runs, and reruns the notebook, so marimo-export leaves that work to marimo and talks to it as a client over HTTP. The server it talks to is a [host](concepts/hosts-and-adapters). For the quickstart, `marimo-export record` starts one with `marimo edit` on a private copy of the notebook folder.

The host represents everything it serves as **records**, each with an id: notebooks, cells, runs, and a `host` record listing the operations the host offers. A freshly connected client holds none of them.

</ScrollyStep>
<ScrollyStep figure="host" :state="1" number="3" title="Client and host" caption="The stream delivers the notebook record, then `ready`. The client now holds a copy.">

### A stream keeps the client's view of the host current

Before marimo-export can run cells or read results, it needs the host's current records and a way to receive updates without polling. It opens a [server-sent event](https://html.spec.whatwg.org/multipage/server-sent-events.html) stream, a long-lived HTTP response where each record arrives whole in one event.

The request names the kinds of record it selects, here `host`, `project`, and `notebook`. Every new stream starts with the records of those kinds that the host currently holds and closes that batch with a `ready` event carrying empty data and a **cursor** (`c6b4ea6f-2`) marking a position in the stream.

</ScrollyStep>
<ScrollyStep figure="host" :state="2" number="3" title="Client and host" caption="The host accepts the command with `202`. A stream of `runtime` records reports the runtime `ready`.">

### Commands go over HTTP, and their results arrive on a stream

Starting a notebook runtime or running cells can take time, so the client sends an HTTP command and reads the outcome from the event stream. Here `PUT B/runtime` asks the host to start the notebook's runtime, and the host answers `202` with a runtime record in state `starting` to confirm the work is accepted.

The result arrives on a stream. The client opens one for the notebook's runtime record with `GET B/events?kinds=runtime`, and the record arrives in state `ready` with `marimo_version` `0.26.0`.

</ScrollyStep>
<ScrollyStep figure="host" :state="3" number="4" title="A run settles" caption="Run `run-3zhafeftg0n2nb7v` completes with outcome `succeeded`.">

### The client waits until every cell has run

The client must wait for every requested cell to finish before reading any value. `POST B/runtime/runs` names the four cells, each with its **etag**, a token identifying the version of the cell submitted for execution. The host answers `202` with run `run-3zhafeftg0n2nb7v` in state `queued`.

A stream of `run` records, opened with `GET B/events?kinds=run` before the POST, reports that run as `queued`, `running`, and `completed` with outcome `succeeded`. Each distinct runtime command carries its own `Idempotency-Key` header that a retry reuses, and the run events repeat that key as `request_id` so the client matches each outcome to the command that asked for it.

</ScrollyStep>
<ScrollyStep figure="host" :state="4" number="5" title="Variable records" caption="Each card shows a variable's name. Its badge shows an execution id prefix and an update count.">

### Revisions name the exact value a read saw

A variable can be recomputed several times during a recording, so the client needs a way to name one exact value and detect if it changes underneath a read. After the run, the host holds a record for each notebook variable with an id, a name, and a **revision** naming the execution that produced it and the update count since.

Here <EntityRef e="summary">`summary`</EntityRef> is at execution `e282c062`, update `0`. marimo-export binds every read to a revision and checks it again before saving a state.

</ScrollyStep>
</Scrolly>

## Record the `weekly` state

<Scrolly>
<ScrollyStep figure="weekly" :state="0" number="6" title="The weekly state" caption="`weekly` resolves to the baseline. The recorder sends no write.">

### `weekly` keeps the slider's starting value

Any state row that leaves an input out inherits whatever value the notebook starts with, so the recorder inspects the notebook's current inputs first. It finds <EntityRef e="days">`days`</EntityRef> among the variable records, recognizes it as a [control](concepts/states-and-inputs#controls-and-ordinary-inputs) (a marimo UI element), and reads <EntityRef e="days" s="weekly">`days.value`</EntityRef> as JSON to get `7`.

That value is the baseline. Because <EntityRef s="weekly">`weekly`</EntityRef> assigns no inputs, its input vector is <EntityRef e="days" s="weekly">`{"days":7}`</EntityRef> and the recorder leaves the slider alone.

</ScrollyStep>
<ScrollyStep figure="weekly" :state="1" number="6" title="The weekly state" caption="The stream delivers 21 events. The recorder keeps 17 records, ending at cursor `c6b4ea6f-101`.">

### A snapshot fixes the notebook's state before any read

To prove that every read in a state comes from the same notebook state, the recorder first takes a [notebook snapshot](concepts/recordings#manifest-and-state-documents) from one stream of the notebook's current records. The stream delivers 21 events. Four of them describe scratch work, the two scratch runs that read the slider and their executions, and the recorder filters them out. It keeps the other 17 as records: the notebook, four cells, the document, the runtime, the run, four executions, four variables, and the closing `ready` at cursor `c6b4ea6f-101`.

The variable revisions in this snapshot become the reference for the reads that follow.

</ScrollyStep>
<ScrollyStep figure="weekly" :state="2" number="6" title="The weekly state" caption="The reads decode to 32 bytes of JSON and 172 bytes of rendered Markdown.">

### Each value is read inside the runtime

Live Python objects stay inside the notebook's runtime, so the client runs each read there to turn the variable into bytes. For each named read it posts a small Python program to `B/runtime/execute`. The host answers `202` with a queued scratch execution that runs beside the notebook's variables, and its result arrives on the stream as an `output` event.

The <EntityRef e="summary">`summary`</EntityRef> output is a 282-byte JSON envelope whose payload decodes to 32 bytes of `application/json`, and <EntityRef e="report">`report`</EntityRef> is 172 bytes of `text/markdown`, marimo's display form. The client matches each output to its scratch execution and checks the variable's id and revision on the same stream against the snapshot.

</ScrollyStep>
<ScrollyStep figure="weekly" :state="3" number="6" title="The weekly state" caption="The 17 records kept match the snapshot. The `weekly` state document is staged.">

### A second snapshot shows nothing changed during the reads

A variable could change while reads are in flight, mixing results from two different states.

After the reads, the recorder streams the notebook's records once more. This stream delivers 25 events, because each named read added a scratch run and its execution. The same filter keeps 17 records, and they match the snapshot. The `ready` cursor differs between streams, and here it reads `c6b4ea6f-137`.

Because the records stayed unchanged under the reads, the recorder stages the 7,077-byte **state document** for <EntityRef s="weekly">`weekly`</EntityRef>, with a SHA-256 digest starting `3660c7f1c3b0`.

</ScrollyStep>
</Scrolly>

## Move the slider and record `monthly`

<Scrolly>
<ScrollyStep figure="monthly" :state="0" number="7" title="The monthly state" caption="The editor accepts the write of 30 once the request carries the editor page's token.">

### marimo-export sets the slider to 30

Recording <EntityRef s="monthly">`monthly`</EntityRef> requires setting <EntityRef e="days">`days`</EntityRef> to 30. Host Protocol v1 covers runtimes, runs, and documents, while writing a widget is a host-specific capability beyond it. Once the built-in adapter identifies a marimo host, it binds a **driver** for widget writes.

The driver posts the new value to marimo's editor endpoint. The first attempt returns `401` because the endpoint also expects the editor page's server token, so the driver reads the token with `GET /`, repeats the POST, and receives `200` with `{"success":true}`.

</ScrollyStep>
<ScrollyStep figure="monthly" :state="1" number="7" title="The monthly state" caption="`days` reads 30 at update 1. `summary` and `report` come from new executions.">

### Dependent cells rerun before anything is read

Changing a control reruns dependent cells asynchronously, so the recorder waits for that reactive run to settle before reading any value. marimo starts a run with origin `runtime`, and the driver queues a scratch run of `pass` behind it and follows that run to `completed`.

The updated variable records confirm the new state: <EntityRef e="days">`days`</EntityRef> keeps its execution, moves to update `1`, and reads 30, while <EntityRef e="summary">`summary`</EntityRef> and <EntityRef e="report">`report`</EntityRef> come from new executions, `48cb3e95` and `4e478913`, each at update `0`.

</ScrollyStep>
<ScrollyStep figure="monthly" :state="2" number="7" title="The monthly state" caption="The `monthly` state document is staged with reads bound to the new revisions.">

### The snapshot, reads, and recheck repeat at the new revisions

Each state needs its own consistent snapshot and verified reads, so the recorder runs the same snapshot, read, and recheck cycle at the new revisions. The two streams deliver 30 and 34 events. The filter keeps 18 records from each. The extra record is marimo's reactive run, which the snapshot keeps beside the first run.

The <EntityRef e="summary">`summary`</EntityRef> payload decodes to 34 bytes, and the <EntityRef e="report">`report`</EntityRef> display output is 175. The staged state document for <EntityRef s="monthly">`monthly`</EntityRef> is 7,489 bytes, and its digest starts `20cf08b9d5d3`.

</ScrollyStep>
<ScrollyStep figure="monthly" :state="3" number="8" title="After the last state" caption="The quickstart CLI skips restoration and closes its private copy. With `restore=True`, the recorder writes 7 back.">

### Your notebook file stays as you wrote it

Exporting states should leave the author's source file and any open editor session intact. For the quickstart, `marimo-export record` launched an [owned host](concepts/hosts-and-adapters#owned-hosts-vs-borrowed-hosts) on a private copy of the notebook folder, passed `restore=False`, and closed both on exit, reporting `restoration: skipped` while the authored `report.py` stays as written.

With `restore=True`, its default, `record()` [restores](reference/recorder#restoring-inputs) each control it wrote. A second run on a live private copy wrote 30, wrote 7 back, and reported `restored`. On a **borrowed host** belonging to another process such as an open editor, restoration reports `conflict` if another client edited the control meanwhile.

</ScrollyStep>
</Scrolly>

## How a Python value becomes portable bytes

<Scrolly>
<ScrollyStep figure="encoding" :state="0" number="9" title="Encoding and decoding" caption="Each request runs as a scratch execution in the notebook's runtime.">

### The read program runs where the value lives

A notebook value can be a dataframe, a figure, or any other Python object that only the notebook's runtime knows how to inspect. marimo-export leaves the object where it lives and sends a [read program](reference/read-program) into the runtime, naming the variable, accepted media types, and any transform or rules.

The program runs as a scratch execution that belongs to no cell, copies the notebook's globals, and looks up <EntityRef e="summary">`summary`</EntityRef> by name.

</ScrollyStep>
<ScrollyStep figure="encoding" :state="1" number="9" title="Encoding and decoding" caption="The dictionary leaves the runtime as 32 bytes of `application/json`.">

### Data reads encode the value in an accepted media type

Downstream apps need portable bytes in a format they can parse, so the read program calls [`represent`](reference/python/values#represent) to encode the value in the first accepted media type the value supports. A concrete media type such as `application/json` asks for data, and a [transform](reference/python/values#transform), when present, reshapes the value first.

`represent` encodes dictionaries, numbers, and strings as JSON directly, turning <EntityRef e="summary">`summary`</EntityRef> into 32 bytes returned in an envelope with its SHA-256 digest. [Rules](reference/python/values#rules) convert types that need it first, such as dataclasses, NumPy arrays, and Polars dataframes, with caller rules ahead of `DEFAULT_RULES`.

</ScrollyStep>
<ScrollyStep figure="encoding" :state="2" number="9" title="Encoding and decoding" caption="marimo renders `report` as 172 bytes of `text/markdown`, recorded under `*/*`.">

### Display reads keep the notebook's own rendering

Sometimes a consumer wants the rendered view the notebook itself shows, with no custom formatting code in the app. Leaving `accept` empty on <EntityRef e="report">`report`</EntityRef> asks for display form: the read program returns the live Markdown object as its final expression, and marimo formats it the way it formats a cell's output.

The state document keeps the request `accept: []`, the accepted preference `*/*`, and the media type marimo chose, `text/markdown`, as separate fields. marimo labels its Markdown output `text/markdown`, and the 172 bytes hold the HTML it rendered.

</ScrollyStep>
<ScrollyStep figure="encoding" :state="3" number="9" title="Encoding and decoding" caption="`json()` and `text()` decode the bytes the runtime encoded.">

### Apps decode the bytes with their own libraries

Storing verified bytes alongside their media type lets any reader decode results in its own language and libraries. Each read returns a [`MediaValue`](reference/browser-api#state-mediavalue-and-extensionhandle) holding those bytes and their media type.

`json()` parses JSON, `text()` decodes UTF-8 text, and `bytes` hands raw bytes to the application. The media type tells the application which decoder to use, such as passing `bytes` for an [Arrow table](guide/browser-applications#decode-tables-charts-and-images) into an Arrow library.

</ScrollyStep>
</Scrolly>

## The recording is verified before it is published

<Scrolly>
<ScrollyStep figure="recording" :state="0" number="10" title="The recording" caption="Two state documents and four media files wait in the staging directory.">

### Each file is named by the hash of its bytes

Naming files by a cryptographic hash lets identical results be stored once and makes any corrupted or modified byte detectable. As each state is captured, the recorder writes its state document and media files into a staging directory beside the destination, named by the [SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) digest of their exact bytes.

Two reads with identical bytes share one media file. Here all four reads differ, so the [recording](concepts/recordings) holds four media files and two state documents.

</ScrollyStep>
<ScrollyStep figure="recording" :state="1" number="10" title="The recording" caption="`recording.json` references both state documents by digest and size.">

### `recording.json` indexes every state

A reader needs a single entry point to find states by alias or input vector and learn what every referenced file must hash to. The **manifest**, `recording.json`, is written last.

It maps each alias and input vector to a state document by digest and byte size, and it names <EntityRef s="weekly">`weekly`</EntityRef> as the default. Each state document references its media the same way, so starting at the manifest a reader can reach every file and verify its bytes.

</ScrollyStep>
<ScrollyStep figure="recording" :state="2" number="10" title="The recording" caption="The manifest validates, six referenced files verify, and seven files are installed at `dist/report`.">

### Nothing is installed until every file checks out

A failed capture must never break an already published recording. Before publishing, the recorder opens the staged recording, validates the 981-byte manifest, and [verifies](concepts/integrity-and-trust) the two state documents and four media files against their recorded sizes and digests. It follows the manifest, which lists <EntityRef s="monthly">`monthly`</EntityRef> first, and checks each state document and then its media before it opens the next document.

Only after every check passes does it install the seven files at `dist/report` and shut down the owned host. A capture that fails before this point leaves the previous `dist/report` in place.

</ScrollyStep>
</Scrolly>

## Open the recording in a browser with no Python

<Scrolly>
<ScrollyStep figure="reader" :state="0" number="11" title="The browser reader" caption="One request returns the 981-byte manifest.">

### The app first loads only the manifest

A static app should open quickly without downloading every recorded state up front. With the host gone and the directory on any static file server, [`@marimo-team/marimo-export`](reference/browser-api) starts with one request for `recording.json`.

`openRecording()` validates the manifest and fetches nothing else. The default state is <EntityRef s="weekly">`weekly`</EntityRef>, and both states are listed with their aliases and input vectors.

</ScrollyStep>
<ScrollyStep figure="reader" :state="1" number="11" title="The browser reader" caption="The `monthly` state document matches the manifest's size and digest.">

### Selecting a state fetches and verifies one document

When the app needs one state, the reader downloads only that state document and checks its integrity before trusting any field. <EntityRef s="monthly">`recording.state("monthly")`</EntityRef> looks up the alias in the manifest, fetches that document, and checks its byte length and SHA-256 digest with [Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto), which requires a secure context such as HTTPS or `localhost`.

Selecting by input vector with <EntityRef e="days" s="monthly">`recording.state({ days: 30 })`</EntityRef> resolves to the same file. In this run that call issued a second GET for it.

</ScrollyStep>
<ScrollyStep figure="reader" :state="2" number="11" title="The browser reader" caption="Each read fetches one verified media file. Decoding stays in the browser.">

### Each read fetches, verifies, and decodes one file

An app downloads only the specific values it needs to display. <EntityRef e="summary" s="monthly">`monthly.read("summary")`</EntityRef> fetches one media file and checks its size and SHA-256 digest the same way. Decoding happens in memory: `json()` turns those 34 bytes into <EntityRef e="summary" s="monthly">`{"days":30,"label":"Last 30 days"}`</EntityRef>, and `text()` turns the <EntityRef e="report">`report`</EntityRef> bytes into its rendered HTML.

The application decides how to present each result. The quickstart app shows <EntityRef e="summary">`summary`</EntityRef> as text and parses <EntityRef e="report">`report`</EntityRef> as HTML.

</ScrollyStep>
</Scrolly>

## Try the recorded app

The quickstart app below runs against a recording of `report.py` built with these docs, with no Python process behind it. Each button selects a state by alias and reads <EntityRef e="summary">`summary`</EntityRef> and <EntityRef e="report">`report`</EntityRef> from static files.

<StaticApp example="quickstart" />

Build an app like this in [Use a recording in a browser app](guide/browser-applications), or look up any term from this page in the [glossary](concepts/glossary).
