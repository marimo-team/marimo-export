# Proposed marimo capabilities

A publisher needs a figure at slider values 2 and 5. The notebook author
is working at 3. A recorder can drive an owned host over a private copy,
collect media, and close the host. These proposals would let other host
clients obtain the same results on an owned host or borrowed host with
fewer assumptions about execution and storage.

## A revision-bound read

Let a client request a variable or a selected part of it using ordered
media preferences. Return the revision actually read and either inline
media or a handle to bytes. Specify the lifetime of each handle. Check
the grant when issuing the handle and when serving its bytes.

For example, an application can request both an SVG and a scalar for the
same document revision. If the author edits a cell between the reads, the
client must be able to obtain a consistent pair or receive a conflict.
`marimo-export` currently stamps reads and compares snapshots around
capture. See [host communication](../architecture/live-transport-and-processes.md).

## Control updates and settled runs

Address a particular control instance and its owning runtime in a write.
Let the client require a particular revision atomically at submission.
Correlate the confirmed frontend value with the reactive work it caused,
including callbacks that schedule another evaluation. Expose enough
recoverable state for an editor reconnecting after an update.

One acceptance case is a control owner that reruns before a queued update
arrives. The update should reach the intended instance or return a
conflict. A client restoring the author's value after recording needs the
same protection against intervening writes.

## Isolated parameterized runs

Allow a host to fork a notebook revision with its own runtime, preserving
the notebook's logical filename and sharing the native computation cache
where permitted. Expose ownership, lifetime, and cancellation of the
fork. Let a caller supply ordinary inputs while preserving other
definitions in the same cell. Include the effective inputs in native cache
identity.

This would support notebook testing as well as parameterized rendering.
A caller targeting an existing runtime should also be able to make its
runtime ID a precondition on submission. The current Host Protocol v1
identifies the runtime after it accepts the request.

## Cache entry format and execution provenance

Publish a versioned schema for marimo's native cache entries and a way to
retrieve the return value restored or saved by a specified execution. An
execution result should identify whether the cell ran, the typed
representation available, its digest where applicable, and when the bytes
are readable. A handle needs a defined lifetime if another process can
replace or prune the cache entry. Keep the runtime's verification and
signing policy attached to this read.

For a cold and a warm execution of the same cell, the current recorder can
read equivalent values. An application that needs the original stored
bytes would use this execution result. Console items on restored
executions need an explicit replay contract as well. Supporting the
configured cache store for automatic cell caching would also let owners
share cache storage between runs through host configuration.

A warm run should also initialize runtime hooks that execute after a
restored cell. One regression case is a matplotlib figure followed by a
slider. Run it on fresh hosts sharing the same cell cache and check that
both runs complete and expose the control.

## Canonical rendered snapshots

Freeze the cell output, console, outcome, and reachable files of a cell at a
specified execution revision. Include the interactive model graph and
binary buffers when a display depends on them. Preserve shared model
references and specify when callers may release the snapshot.

[Host Protocol v1](https://github.com/marimo-team/marimo/blob/0.26.0/protocols/host/spec.md)
allows cell output and console to change after an execution completes. A frozen
result would give publishers a single point at which they can copy the
bytes and close the runtime. Consumers could then reuse it across formats
and choose their own rendering policy.
