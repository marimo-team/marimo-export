---
title: "How marimo-export works"
description: "Follow one recording of the quickstart through marimo's Host Protocol v1, with the requests, events, revisions, files, and digests of a real run."
aside: false
---

# How marimo-export works

marimo-export is a client of a [marimo](https://marimo.io/) host. It asks the host to run a notebook at chosen input values, reads each result in the runtime that holds it, and writes the answers to static files. A browser opens those files later with no Python process and no host.

This page follows the [quickstart](guide/getting-started) through one recording. That run made 80 HTTP requests against marimo 0.26.0, and the figures show selected exchanges from it. Every path, status, revision, byte count, and digest prefix in them comes from that run and its recording, apart from the second run that Figure 8 labels. In the figures, `B` stands for the notebook's API path, `/api/marimo/v1/notebooks/nb-nbh8tkby5vbkvbke`.

## The notebook and its state space

<Scrolly>
<ScrollyStep figure="notebook" :state="0" number="1" title="The notebook" :ticks="3" caption="The `summary` and `report` cells read `days`. Both rerun when the slider moves.">

### A notebook defines the report

`report.py` has four cells. One creates a `days` slider. The next builds a `summary` dictionary from the slider's value, and the last renders a `report` in Markdown from both.

marimo is reactive. Moving the slider reruns every cell that reads `days`, so one input change yields a complete new set of results.

</ScrollyStep>
<ScrollyStep figure="notebook" :state="1" number="2" title="The recording plan" :ticks="2" caption='The plan resolves to the input vectors `{"days":7}` and `{"days":30}`.'>

### A recording plan names the states

A [recording plan](reference/recording-plan) lists the [states](concepts/states-and-inputs) to record. Each state row assigns inputs by name. `weekly: {}` assigns none, so it inherits the **baseline**, the value the slider holds before the recorder changes anything. `monthly` sets `days` to 30.

Each row resolves to a complete **input vector**, one value for every input. `weekly` and `monthly` are the **aliases** of those vectors.

</ScrollyStep>
<ScrollyStep figure="notebook" :state="2" number="2" title="The recording plan" :ticks="2" caption="Both states record `summary` as JSON data and `report` in display form.">

### Named reads select the values to keep

A [named read](concepts/outputs-and-representations) names a notebook variable and the **media type** to record it in. `summary` asks for `application/json`, which is a request for data. `report` leaves `accept` out, which asks for the **display form**, the rendering the notebook itself would show.

`outputs: []` selects no cell outputs. Each state keeps the notebook's structure and these two reads.

</ScrollyStep>
</Scrolly>

## The host and its client

<Scrolly>
<ScrollyStep figure="host" :state="0" number="3" title="Client and host" :ticks="2" caption="The host holds a notebook record. The client holds nothing yet.">

### marimo is the host, and marimo-export is its client

A [host](concepts/hosts-and-adapters) is a local server that speaks [Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md), marimo's HTTP API for running notebooks and reading their results. The quickstart command starts one with `marimo edit` on a private copy of the notebook folder.

The host holds **records**. Each record describes one thing the host serves, such as a notebook, a cell, or a run, and most carry an id. The `host` record describes the host itself and lists the operations it offers. A client that has just connected holds none of them.

</ScrollyStep>
<ScrollyStep figure="host" :state="1" number="3" title="Client and host" :ticks="3" caption="The stream delivers the notebook record, then `ready`. The client now holds a copy.">

### Events arrive on a stream

The client opens a [server-sent event](https://html.spec.whatwg.org/multipage/server-sent-events.html) stream, a long-lived HTTP response on which the host sends events. A record arrives whole in one event.

A new stream starts with the records the host holds now. Here those are the `host`, `project`, and `notebook` records. A `ready` event closes them. It carries empty data and a **cursor**, here `c6b4ea6f-2`, which is a position in the stream.

</ScrollyStep>
<ScrollyStep figure="host" :state="2" number="3" title="Client and host" :ticks="4" caption="The host accepts the command with `202`. The stream reports the runtime `ready`.">

### Commands go over HTTP

To change anything, the client sends a command, an HTTP request that names an action. `PUT B/runtime` asks the host to start the notebook's runtime. The host answers `202` with a runtime record in state `starting`.

The `202` means the host accepted the work. The result arrives on the stream, where the runtime record returns in state `ready` with `marimo_version` `0.26.0`.

</ScrollyStep>
<ScrollyStep figure="host" :state="3" number="4" title="A run settles" :ticks="8" caption="Run `run-3zhafeftg0n2nb7v` completes with outcome `succeeded`.">

### A run settles through its records

`POST B/runtime/runs` names the four cells, each with its **etag**, a token that identifies the version of the cell submitted for execution. The host answers `202` with run `run-3zhafeftg0n2nb7v` in state `queued`.

The stream then sends the same run three times, as `queued`, `running`, and `completed` with outcome `succeeded`. Each distinct runtime command in this run carries its own `Idempotency-Key` header, and a retry of a command reuses its key. These events repeat the key as their `request_id`, which ties the result to the request that asked for it.

</ScrollyStep>
<ScrollyStep figure="host" :state="4" number="5" title="Variable records" :ticks="3" caption="Each card shows a variable's name. Its badge shows an execution id prefix and an update count.">

### Variable records carry revisions

After the run, the host holds a record for each variable the notebook defines, with an id, a name, and a revision. A variable's **revision** names the execution that produced its value and counts the updates since. `summary` is at execution `e282c062`, update `0`.

A revision lets the client say exactly which value it means. marimo-export binds every read to one and checks it again before it saves a state.

</ScrollyStep>
</Scrolly>

## Recording the `weekly` state

<Scrolly>
<ScrollyStep figure="weekly" :state="0" number="6" title="The weekly state" :ticks="4" caption="`weekly` resolves to the baseline. The recorder sends no write.">

### The baseline already matches `weekly`

The recorder first reads what the notebook holds. It finds `days` among the variable records, recognizes it as a [control](concepts/states-and-inputs#controls-and-ordinary-inputs), a marimo UI element, and reads `days.value` as JSON. The answer is `7`.

That value is the baseline. The `weekly` row assigns nothing, so its input vector is `{"days":7}` and the recorder leaves the slider alone.

</ScrollyStep>
<ScrollyStep figure="weekly" :state="1" number="6" title="The weekly state" :ticks="3" caption="The recorder keeps 17 records, ending at cursor `c6b4ea6f-101`.">

### The notebook snapshot precedes the named reads

Before either named read, the recorder takes the [notebook snapshot](concepts/recordings#manifest-and-state-documents) from one stream of the notebook's current records. It keeps 17 of them: the notebook, four cells, the document, the runtime, the run, four executions, four variables, and the closing `ready` at cursor `c6b4ea6f-101`.

The variable revisions in this snapshot become the reference for the reads that follow.

</ScrollyStep>
<ScrollyStep figure="weekly" :state="2" number="6" title="The weekly state" :ticks="8" caption="The reads decode to 32 bytes of JSON and 172 bytes of rendered Markdown.">

### Each read runs in the runtime

For each named read the client posts a small Python program to `B/runtime/execute`. The host answers `202` with a queued run. The program runs beside the notebook's variables as a scratch execution, and its result arrives on the stream as an `output` event.

The `summary` output is a 282-byte JSON envelope whose payload decodes to 32 bytes of `application/json`. The `report` output is 172 bytes of `text/markdown`, marimo's display form. The client matches each output to its scratch execution. It reads the variable's id and revision from the variable records on the same stream and compares both with the snapshot.

</ScrollyStep>
<ScrollyStep figure="weekly" :state="3" number="6" title="The weekly state" :ticks="4" caption="The records match the snapshot. The `weekly` state document is staged.">

### The snapshot is checked again

After the reads, the recorder streams the notebook's records once more and compares them with the snapshot. The same 17 records come back. The `ready` cursor differs between subscriptions, and here it reads `c6b4ea6f-137`.

With the records unchanged under the reads, the recorder stages the **state document** for `weekly`. It is 7,077 bytes, and its SHA-256 digest starts `3660c7f1c3b0`.

</ScrollyStep>
</Scrolly>

## Recording the `monthly` state

<Scrolly>
<ScrollyStep figure="monthly" :state="0" number="7" title="The monthly state" :ticks="5" caption="The slider moves to 30 once the request carries the editor page's token.">

### One write moves the slider

`monthly` assigns `days: 30`, so the recorder has to change a control. Host Protocol v1 covers runtimes, runs, and documents. A widget write is a capability beyond it, so an [adapter](concepts/hosts-and-adapters#adapters-and-driver-slots) binds a **driver** for that job once it identifies a marimo host.

The driver posts the new value to marimo's editor endpoint. The first attempt returns `401`, because the endpoint also expects the editor page's server token. The driver reads the token with `GET /`, repeats the POST, and receives `200` with `{"success":true}`.

</ScrollyStep>
<ScrollyStep figure="monthly" :state="1" number="7" title="The monthly state" :ticks="5" caption="`days` moves to update 1. `summary` and `report` come from new executions.">

### The reactive run settles at new revisions

marimo reacts to the write by rerunning the dependent cells in a run of its own, with origin `runtime`. To learn when that work is finished, the driver queues a scratch run of `pass` behind it and follows that run to `completed`.

The variable records show the change. `days` keeps its execution and moves to update `1`. `summary` and `report` come from new executions, `48cb3e95` and `4e478913`, each at update `0`.

</ScrollyStep>
<ScrollyStep figure="monthly" :state="2" number="7" title="The monthly state" :ticks="7" caption="The `monthly` state document is staged with reads bound to the new revisions.">

### The same capture runs at the new revisions

The recorder repeats the capture: a snapshot, the two reads, and a second check. The snapshot keeps 18 records this time, because the reactive run joins the first one.

The `summary` payload decodes to 34 bytes, and the `report` display output is 175. The staged state document is 7,489 bytes, and its digest starts `20cf08b9d5d3`.

</ScrollyStep>
<ScrollyStep figure="monthly" :state="3" number="8" title="After the last state" :ticks="4" caption="The quickstart CLI skips restoration and closes its private copy. With `restore=True`, the recorder writes 7 back.">

### `restore` decides whether the slider goes back

The quickstart ran on an [owned host](concepts/hosts-and-adapters#owned-hosts-vs-borrowed-hosts). `marimo-export record` launched it on a private copy of the notebook folder, passed `restore=False`, and closed both when it finished, so the run reports `restoration: skipped`. The authored `report.py` stays as written.

With `restore=True`, its default, `record()` [restores](reference/recorder#restoring-inputs) each control it wrote. A second run on a live host, also a private copy, wrote 30, wrote 7 back, and reported `restored`. On a **borrowed host**, which belongs to another process such as an open editor, restoration reports `conflict` when another client edited the control meanwhile.

</ScrollyStep>
</Scrolly>

## Encoding where the value lives

<Scrolly>
<ScrollyStep figure="encoding" :state="0" number="9" title="Encoding and decoding" :ticks="2" caption="Each request runs as a scratch execution in the notebook's runtime.">

### The read program travels to the value

A notebook value can be a dataframe, a figure, or any other Python object. marimo-export leaves it in the runtime and sends the [read program](reference/read-program) to it. The request for `summary` names the variable, the accepted media types, and any transform or rules.

The program runs as a scratch execution that belongs to no cell. It copies the notebook's globals and looks the variable up by name.

</ScrollyStep>
<ScrollyStep figure="encoding" :state="1" number="9" title="Encoding and decoding" :ticks="2" caption="The dictionary leaves the runtime as 32 bytes of `application/json`.">

### `represent` encodes the value

Inside the program, [`represent`](reference/python/values#represent) encodes the value into bytes. It tries the accepted media types in order and answers in the first one the value supports. A concrete media type such as `application/json` asks for data. A [transform](reference/python/values#transform), when a read has one, reshapes the value before this step.

`represent` encodes a dictionary, a number, or a string as JSON directly, so this dictionary became 32 bytes, and the program returned them in an envelope with their SHA-256 digest. [Rules](reference/python/values#rules) convert the types that need it first, such as dataclasses, NumPy arrays, and Polars dataframes, with the caller's rules ahead of `DEFAULT_RULES`.

</ScrollyStep>
<ScrollyStep figure="encoding" :state="2" number="9" title="Encoding and decoding" :ticks="2" caption="marimo renders `report` as 172 bytes of `text/markdown`, recorded under `*/*`.">

### Display form is the host's own rendering

`report` has an empty `accept` list, which asks for display form. The program returns the live Markdown object as its final expression, and marimo formats it the way it formats a cell's output.

The state document keeps the request `accept: []`, the accepted preference `*/*`, and the media type marimo chose, `text/markdown`, as separate fields. The 172 bytes are rendered HTML.

</ScrollyStep>
<ScrollyStep figure="encoding" :state="3" number="9" title="Encoding and decoding" :ticks="1" caption="`json()` and `text()` decode the bytes the runtime encoded.">

### The reader decodes what the runtime encoded

Decoding happens wherever the recording is read. A read returns a [`MediaValue`](reference/browser-api#state-mediavalue-and-extensionhandle) with the verified bytes and their media type. `json()` parses JSON, `text()` decodes UTF-8 text, and `bytes` hands the raw bytes to the application.

The media type tells the application which decoder to use. An [Arrow table](guide/browser-applications#decode-tables-charts-and-images), for example, goes from `bytes` into an Arrow library.

</ScrollyStep>
</Scrolly>

## The recording on disk

<Scrolly>
<ScrollyStep figure="recording" :state="0" number="10" title="The recording" :ticks="2" caption="Two state documents and four media files wait in the staging directory.">

### Files are named by their bytes

As each state is captured, the recorder writes its files into a staging directory beside the destination. Every state document and media file is named by the [SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) digest of its exact bytes.

Two reads with identical bytes would share one media file. Here all four reads differ, so the [recording](concepts/recordings) holds four media files and two state documents.

</ScrollyStep>
<ScrollyStep figure="recording" :state="1" number="10" title="The recording" :ticks="2" caption="`recording.json` references both state documents by digest and size.">

### One manifest indexes the states

The **manifest**, `recording.json`, is written last. It maps each alias and input vector to a state document by digest and byte size, and it names `weekly` as the default.

Each state document references its media the same way. Starting at the manifest, a reader can reach every file and knows what each one must hash to.

</ScrollyStep>
<ScrollyStep figure="recording" :state="2" number="10" title="The recording" :ticks="4" caption="The manifest validates, six referenced files verify, and seven files are installed at `dist/report`.">

### Verified first, then installed

Before publishing, the recorder opens the staged recording. It validates the 981-byte manifest, then [verifies](concepts/integrity-and-trust) the two state documents and four media files against their recorded sizes and digests. Then it installs the directory at `dist/report`.

A capture that fails before this point leaves the previous `dist/report` in place. This run committed seven files, and the owned host shut down afterwards.

</ScrollyStep>
</Scrolly>

## Reopening with no Python

<Scrolly>
<ScrollyStep figure="reader" :state="0" number="11" title="The browser reader" :ticks="3" caption="One request returns the 981-byte manifest.">

### The reader opens the manifest

The host has exited. What remains is a directory that any static file server can serve. The browser reader, [`@marimo-team/marimo-export`](reference/browser-api), starts with one request for `recording.json`.

`openRecording()` validates the manifest and fetches nothing else. The default state is `weekly`, and both states are listed with their aliases and input vectors.

</ScrollyStep>
<ScrollyStep figure="reader" :state="1" number="11" title="The browser reader" :ticks="3" caption="The `monthly` state document matches the manifest's size and digest.">

### Selecting a state verifies its document

`recording.state("monthly")` looks the alias up in the manifest and fetches that state document. The reader checks its byte length and SHA-256 digest against the manifest before it uses any field. A browser computes the digest with [Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto), which needs a secure context, so serve the page over HTTPS or from `localhost`.

Selecting by input vector with `recording.state({ days: 30 })` resolves to the same file. In this run that call issued a second GET for it.

</ScrollyStep>
<ScrollyStep figure="reader" :state="2" number="11" title="The browser reader" :ticks="6" caption="Each read fetches one verified media file. Decoding stays in the browser.">

### Reading verifies and decodes the media

`monthly.read("summary")` fetches one media file and checks it the same way. `json()` decodes its 34 bytes to `{"days":30,"label":"Last 30 days"}`, and `text()` decodes the report to its rendered HTML. Decoding issues no request.

The application decides what to do with each result. The quickstart app shows the summary as text and parses the report as HTML.

</ScrollyStep>
</Scrolly>

## The static app

The quickstart app below makes the same calls against a recording of the same notebook, built with these docs. Each button selects a state by alias and reads `summary` and `report` from static files.

<StaticApp example="quickstart" />

Build an app like this in [Use a recording in a browser app](guide/browser-applications), or look up any term from this page in the [glossary](concepts/glossary).
