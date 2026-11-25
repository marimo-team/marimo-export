# Proposed marimo capabilities

A publisher wants an SVG of a notebook chart at slider values 2 and 5. The
author has the notebook open at 3. The publisher needs the bytes for each
requested state, and the author's next interaction should still start at 3.

The [marimo host protocol](https://github.com/marimo-team/marimo/blob/cfc323fa2/protocols/host/spec.md)
already lets a client discover a notebook, start its runtime, run cells by ID
and etag, execute scratch code, follow results, and cancel a particular run.
The capabilities proposed here concern what an execution can produce and how
long the result remains valid. A report generator, a notebook testing tool,
and an interactive editor could use them independently of marimo-export's
state space, repository, and delivery format.

## Cache entry format and execution results

Publish a versioned schema for the native cache entry. Document how an inline
return, a typed blob, its metadata, and an optional signature are represented.
State which changes readers can accept and when marimo recomputes an entry.
Marimo's current [cache records](https://github.com/marimo-team/marimo/blob/cfc323fa2/marimo/_save/stubs/lazy_stub.py)
already distinguish these forms.

Give a producer a way to ask for the return that a particular cell execution
restored or saved. The result should identify the execution, say whether its
cell ran or was restored, and supply the value or a handle to typed bytes. A
successful read should establish that pending writes are visible and apply
the runtime's configured verification policy. A digest lets the producer
check the bytes after copying them. A verified signature additionally
establishes that a trusted signer vouched for them.

For example, exporting an Arrow table after a cold run or a cache restore
should return the bytes selected by that execution. Another process can
replace or prune an entry while the export is in progress. Define when the
producer takes ownership of the returned bytes or releases a handle. This
leaves storage layout, writer threads, and physical blob sharing with marimo.
The consumer contract in marimo-export is a [native receipt](../architecture/execution-and-caching.md).

## Isolated parameterized execution

Let a caller run a selected output closure against an independent copy of a
notebook revision. Preserve the logical filename for relative imports,
notebook files, and script metadata. Allow ordinary input overrides while
retaining other definitions from the same cell. Close the copy and its
resources on completion, failure, or cancellation. For a host that exposes
the copy as a separate runtime, the host protocol already gives it a distinct
notebook identity. A caller targeting an existing runtime should be able to
name its expected runtime ID in the request. The host could reject the request
atomically if a restart replaced the kernel between selection and submission.

The effective input values must participate in native cache lookup. For
example, a cell that reads an overridden threshold should reuse work for
the same threshold across runs. The current
[script runner](https://github.com/marimo-team/marimo/blob/cfc323fa2/marimo/_runtime/app/script_runner.py)
disables automatic cell caching when definitions are overridden because a
key derived from the defining cell's code could identify its original value.

Let callers declare a dependency fingerprint before lookup or request live
execution for a selected cell. An SVG conversion could include renderer
options and version in its fingerprint. Capturing a live widget model might
require execution on every run. Marimo already incorporates
[side-effect fingerprints](https://github.com/marimo-team/marimo/blob/cfc323fa2/marimo/_runtime/side_effect.py)
for operations such as watched reads. A fingerprint describes an input to
cache validity. The caller still needs a way to select the value to render.

## Revision-bound values and media

Let a client request one variable or part of it as a preferred media type.
Return the variable revision, media type, and either inline data or a handle
with a defined lifetime. A read can invoke the object's renderer, so value
access needs its own authorization. A host can advertise this capability
independently of scratch execution through the
[experimental feature mechanism](https://github.com/marimo-team/marimo/tree/cfc323fa2/protocols/host/experimental).

For a group of reads, allow the caller to name a revision that every result
must satisfy or request a snapshot that fixes their values. For example, a
chart and its caption must refer to the same run even if the author changes
the slider while the chart bytes are downloading. A client that loses the
revision can discard the group and request a fresh read.

## Controls and settled runs

Give a caller a stable way to select a control within a document revision,
including a child in a composed control. Bind each write to the current
instance, apply the requested frontend value, and report the value the kernel
accepted and the resulting run. When the control's owner reruns while a
write is queued, reject a write addressed to the previous instance.

This would let a consumer collect control values after all reactive work for a
request has settled, including a callback that triggers another evaluation.
An editor can resume from a host snapshot after reconnecting. A producer can
associate one complete input vector with the document revision and execution
that produced it. The
[experimental UI-element design](https://github.com/marimo-team/marimo/blob/174a33161/protocols/host/experimental/ui_element/spec.md)
describes a live instance's lifetime and confirmed value. Persistent
selection across freshly created instances is a further design decision.

## Canonical rendered snapshots

Let a consumer freeze one rendered output or complete cell at a specified
execution revision. Include the final display, console, run outcome, and the
resources the display references. For an interactive output these can include
control values, widget models, buffers, modules, and files. Preserve shared
model references and define when the caller may release each resource.

Host output and console records can change after a run finishes. A client
needs an explicit snapshot boundary to publish a durable result. Marimo's
[session view](https://github.com/marimo-team/marimo/blob/cfc323fa2/marimo/_session/state/session_view.py)
already materializes model-open notifications for static HTML. A rendering
contract could build on that machinery and expose only the resources
reachable from the selected output.

## Offline document inspection

Expose ordered cell IDs, source, names, and configuration for a saved notebook
through a supported parser. A producer can then check an exact prepared
export before starting a kernel. An editor can compare that saved document
with the live revision before recording observations. The host's
[experimental analysis](https://github.com/marimo-team/marimo/blob/cfc323fa2/protocols/host/experimental/analysis/spec.md)
already describes definitions, references, and optional direct parents for a
particular document etag. Keeping the same cell identities in both forms
would let these consumers match source and results.
