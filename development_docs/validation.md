# Validation

Run `make check` for the local gate. It includes Python and TypeScript
checks, example and documentation builds, and isolated package consumers.
Use a narrower check while developing each recording boundary.

## Python and JavaScript readers

The [shared report fixture](../protocols/recording/fixtures/report/) contains
a portable recording. Both readers must return `42` for its weekly
`total` read, select the fortnight state by its input vector, and check
the media referenced by extensions. The
[validity cases](../protocols/recording/cases.json) exercise the two
implementations against the same wire mutations. The same file pins
`negotiate` and the UTF-8 text media rule for both packages, and the
[values-only fixture](../protocols/recording/fixtures/values-only/) holds the
transformed, display, and problem reads that replay tests negotiate against.

```sh
uv run --group test pytest -q packages/python/tests/test_recording_reader.py
pnpm --filter @marimo-team/marimo-export test
```

`pnpm --filter @marimo-team/marimo-export test` runs both the recording
reader tests and the portable JSON suite in `packages/js`.

Exercise unknown aliases, mismatched control values, rejected output
ownership, modified state bytes, missing media, conflicting sizes, and a
caller-raised byte limit. Include `outputs=[]` when a named read should
remain available independently of cell outputs.

## Property and state-machine tests

[Hypothesis](https://hypothesis.readthedocs.io/), a property-based testing
library, generates inputs for a contract stated over every input and shrinks
a failure to its smallest form. The Python tests use it where a contract
spans many inputs or many orders of events:

| Contract                                                                                                   | Test                                                                              |
| ---------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| Restoration returns recorded inputs and reports others' changes                                            | `ControlRestorationMachine` in `test_recording_states.py`                         |
| An unrestored exit sends no control writes                                                                 | `ControlRestorationMachine` in `test_recording_states.py`                         |
| Each distinct state is visited once, starting at the baseline                                              | `test_states_visit_each_vector_once_and_start_at_the_baseline`                    |
| An ordinary override binds before the unchanged final expression                                           | `test_ordinary_overrides.py`                                                      |
| Server-sent events parse the same in every chunking                                                        | `test_remote_sse.py`                                                              |
| Canonical JSON, state spaces, and selectors round-trip                                                     | `test_json.py`, `test_state_space.py`, `test_values.py`                           |
| The nearest class and the later rules source win, JSON data round-trips, and equal sets give equal bytes   | `test_value_rules.py`                                                             |
| The Python and JS readers accept the same recordings                                                       | `test_recording_readers_agree.py`, `packages/js/tests/recording-verdicts.test.ts` |
| `negotiate` picks the first offer for the earliest matching entry, and `*/*` matches only a display answer | `test_media_types.py`                                                             |
| The public API that applications import                                                                    | `test_public_api.py`                                                              |

A state machine has one rule per action a caller or the host takes, and
`invariant`s for what must hold after each one. Model the author's edits and
lost or refused writes as rules, so restoration meets them in any order.
Before keeping a property that found a bug, run it against the code without
the fix and confirm it fails with the counterexample it reported.

`ControlRestorationMachine` drives `_ScopedNotebook`, a mock host that
follows marimo wherever restoration depends on it:

- Each execution has a new ID, and a variable ID names its execution.
- A widget write sets every value it carries, then reruns the cells that
  read those controls, even when a value is unchanged.
- A rerun control holds its constructor value in Python while its retained
  frontend value still describes the prior instance.
- A cell that raises leaves its controls undefined and fails the run.
- A revision's update count is 0 until a client sets the control.
- A write through a view sets the parent element and reruns the view's cell.
- A repeated request key answers with the reply to the request that landed.
- A host can refuse reads, as a host with scoped read grants does for
  undeclared values.
- A dropdown and a radio can map option labels to other values.

The notebook can start with controls that a rerun recreated after a client
set them, and it has an undeclared control built from a declared one and a
view whose parent the author can write directly. Its rules let the author
write controls and edit or run the defining cell, and let any host request
fail, lose its response, or cancel the caller, including requests made
during restoration. After restoration it checks the
[restoration contract](../docs/reference/recorder.md#restoring-inputs).
After at most one failed request during restoration, every input is at its
baseline except the inputs whose restoring write that request left
unconfirmed. After more, every input left away from the baseline is named
in the raised error.
A control that another client recreated before the recorder read the
consequences of its own run or write can be restored without a conflict.
When you change a modelled host behavior, confirm it against marimo's source
or a live host first. Before changing the state driver, run the machine with
`max_examples=3000` and `stateful_step_count=10`.

## Export operation model

`tests/model-check/ExportOperation.tla` is a platform-agnostic
[TLA+](https://lamport.azurewebsites.net/tla/tla.html) formal specification of
`ExportOperation.run(record(...))` on a borrowed host that checks its reads
against the bound `ValueReader`, moves one control away from its baseline,
and restores it. [TLA-ts](https://tla-ts.com), a
TypeScript port of the TLC model checker, visits every reachable state and
reports the shortest trace to a state that breaks an invariant.

```sh
pnpm --filter @marimo-team/model-check model
pnpm --filter @marimo-team/model-check test
```

`model` runs the upstream `tla` command with `ExportOperation.tla` and its
adjacent `ExportOperation.cfg`. It prints a trace and exits nonzero when an
invariant fails. The workspace test checks every configuration, verifies
that the search queue is empty, and checks witnesses and counterexamples.

Each control write is modeled as two atomic steps: **Read** (observe the
current binding value and revision) followed by **Send** (submit the commit
carrying that revision). Two constants select the host's `InputDriver`
concurrency contract, and `Preflight` selects whether the export checks its
reads before moving inputs. Every configuration starts from both a plan the
bound reader serves and one it does not (`reads = "unsupported"`):

| Configuration                                | Modeled driver contract                                                                                 | States / Depth          | Result                                                                                                                                                |
| -------------------------------------------- | ------------------------------------------------------------------------------------------------------- | ----------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `CasMode = "atomic"`, `AllowToctou = TRUE`   | Server-side revision compare-and-set (`atomic_cas = True`). Author edits may land between Read and Send | 233 distinct / depth 13 | All invariants hold everywhere, including `AuthorEditSurvives`                                                                                        |
| `CasMode = "guarded"`, `AllowToctou = FALSE` | Client-guarded write (`atomic_cas = False`) with no interleaving between Read and Send                  | 197 distinct / depth 13 | All invariants hold under the single-step guarded contract                                                                                            |
| `CasMode = "guarded"`, `AllowToctou = TRUE`  | Client-guarded write when an author edit lands between Read and Send                                    | Counterexample traces   | Violates `AuthorEditSurvives` during both move (`inputs = "moved"`) and restore (`inputs = "baseline"`), proving atomic CAS closes that TOCTOU window |
| `Preflight = FALSE`                          | The export reaches an unsupported read at capture                                                       | Counterexample trace    | Violates `NoInputWriteForUnsupportedReads` after `CheckReads`, `MoveRead`, `MoveSend`, proving the preflight keeps inputs unchanged                   |

| Action                            | Source in `packages/python/src/marimo_export/`                               |
| --------------------------------- | ---------------------------------------------------------------------------- |
| `Cancel("cooperative")`           | `ExportOperation.cancel()` or a caller's AnyIO scope                         |
| `Cancel("native")`                | `Task.cancel()`, which `settled()` turns into an AnyIO scope cancel          |
| `AuthorEdit`                      | Another client writes the moved control (advancing its host revision)        |
| `CheckReads`                      | `ValueReader.check()` in `recorder/_record.py`, before `drive_states()`      |
| `MoveRead`, `MoveSend`, `Confirm` | `StateDriver.move()` through `InputDriver.set_values()`, shielded after send |
| `Capture`                         | `capture_state()` in `recorder/_capture.py`                                  |
| `RestoreRead`, `RestoreSend`      | The shielded `drive_states()` exit (`StateDriver.restore()` and `_report()`) |
| `Verify`, `Publish`               | `open_recording(...).verify` and `delivery.commit()`                         |
| `Finish`                          | The `finally` block of `ExportOperation.run()` after `settled()`             |

| Invariant                         | Contract                                                            |
| --------------------------------- | ------------------------------------------------------------------- |
| `AuthorEditSurvives`              | Writes and restoration never overwrite another client's value       |
| `CancelRestoresInputs`            | A cancellation of either kind returns the borrowed control          |
| `MovedInputsReported`             | A control left moved has `restoration` `conflict` or `failed`       |
| `TerminalAfterCleanup`            | The terminal snapshot follows restoration and the export task's end |
| `PublicationReportsDestination`   | `publication` reports the destination for every outcome             |
| `SucceededIsPublished`            | `succeeded` means the new recording is in place                     |
| `CancelledWasRequested`           | `cancelled` follows a cancellation request                          |
| `NoInputWriteForUnsupportedReads` | A plan the bound `ValueReader` cannot serve never changes an input  |

The model has one control, one state move, one cancellation request, one
author edit, and host failures at confirmation, capture, and restoration.
The tests verify:

- **Shared terminal witnesses** in both `atomic` and `guarded` modes,
  including native cancellation restoring borrowed inputs, author edit
  conflicts preserving the edit, cancelled capture preserving the prior
  destination, and native cancellation after commit reporting
  `publication = "committed"`.
- **Atomic CAS conflict rejection witnesses** for both phases: an author
  edit landing between `MoveRead` and `MoveSend` (`casConflict = "move"`,
  `restoration = "not_needed"`, `inputs = "author"`) and between
  `RestoreRead` and `RestoreSend` (`casConflict = "restore"`,
  `restoration = "conflict"`, `inputs = "author"`).
- **Non-CAS TOCTOU counterexamples** under `CasMode = "guarded"` with
  `AllowToctou = TRUE`, demonstrating `AuthorEditSurvives` violations when
  an author edit interleaves between `MoveRead` and `MoveSend` or between
  `RestoreRead` and `RestoreSend`.
- **The read preflight**: a witness that an unsupported plan fails at
  `CheckReads` with `inputs = "baseline"` and no `MoveSend`, and the
  counterexample under `Preflight = FALSE`.

When changing a transition, try the old behavior in the model and inspect
the counterexample beside the Python regression test.

## Live hosts and recording

```sh
uv run --group test pytest -q packages/python/tests/test_host_wire.py packages/python/tests/test_host_lifecycle.py packages/python/tests/test_external_adapters.py
uv run --group test pytest -q packages/python/tests/test_host_values.py packages/python/tests/test_host_widgets.py packages/python/tests/test_value_reads.py
uv run --group test pytest -q packages/python/tests/test_recording_states.py packages/python/tests/test_recording_files.py packages/python/tests/test_record_notebook.py
```

- For discovery, adapter, and lifecycle changes, exercise a separate host
  process and custom `HostAdapter` / `HostLauncher` implementations. Verify
  the copied notebook's relative files, the shared native cache path,
  `ClosedDriver` fallback barriers, the built-in adapter binding nothing on
  a host that is not marimo, and process cleanup when acquisition or the
  caller fails.
- For transport changes, include denied grants, replay cursors, cancellation
  of an accepted run, and closing a stream while a response is pending.
- For ordinary inputs and controls, record more than one distinct input
  vector. Check the read at each state and the baseline after success,
  cancellation, or an extension failure. Cancel through an AnyIO scope and
  through asyncio's `Task.cancel()`, which passes AnyIO shields, while
  restoration runs. Race a control write with an author edit to exercise
  both atomic CAS and client-guarded restoration.
- For cell output or media changes, read a revision-stamped variable, record
  its bytes, stop the host, and verify the complete recording. For transforms
  and rules, read live through `read()` and check the problem's path and fix,
  a nondeterministic transform or rule registration, a raising rule before a
  `*/*` fallback, and the refusal of unsupported or uncompilable source before
  any input changes. Include virtual
  files, dependent CSS assets, and a selected cell beside an omitted cell
  with a large cell output.
- For publication changes, preserve an existing destination when capture
  fails. Check publication warnings at the destination after a successful
  replacement.

The CI matrix provides platform coverage. Use native Windows for changes to
filesystem replacement, directory junctions, or process-tree cleanup.

## Delivery checks

`make docs-build` builds and checks the documented examples and the static
site. For UI changes inspect desktop and narrow layouts, console errors,
state changes, and failed asset requests in a browser.

`make docs-examples-test` serves the built `apps/docs/public/examples/`
output and opens each application tab listed in `apps/docs/example.ts` in
headless Chromium through [Playwright](https://playwright.dev/), a browser
automation library. It selects every saved market view and quickstart report
window and fails on a page or console error, a failed request, a visible
`role="alert"` error panel, or missing recorded content such as the market
chart, its metrics, and the quickstart summary. Run `make docs-examples` first
and install the browser once.

```sh
pnpm --filter @marimo-team/marimo-export-docs exec playwright install --only-shell chromium
make docs-examples-test
```

`make package` installs built artifacts in isolated consumers. Confirm the
installed Python CLI and SDK can open a recording and the packed npm
consumer can select a state and read its verified media. Changes to host
integration should also run with the client and the marimo executable in
separate environments.
