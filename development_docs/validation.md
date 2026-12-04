# Validation

Run `make check` for the local gate. It includes Python and TypeScript
checks, example and documentation builds, and isolated package consumers.
Use a narrower check while developing each recording boundary.

## Python and JavaScript readers

The [shared report fixture](../protocols/recording/fixtures/report/) contains
a portable recording. Both readers must return `42` for its weekly
`total` read, select the fortnight state by its complete inputs, and check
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
remain available independently of the displayed cell outputs.

## Property and state-machine tests

[Hypothesis](https://hypothesis.readthedocs.io/) generates inputs for a
contract stated over every input, and shrinks a failure to its smallest
form. The Python tests use it where a contract spans many inputs or many
orders of events:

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
- A host can refuse value reads, as a host with scoped value-read grants
  does for undeclared values.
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

## Live hosts and recording

```sh
uv run --group test pytest -q packages/python/tests/test_host_wire.py packages/python/tests/test_host_lifecycle.py packages/python/tests/test_external_adapters.py
uv run --group test pytest -q packages/python/tests/test_host_values.py packages/python/tests/test_host_widgets.py packages/python/tests/test_value_reads.py
uv run --group test pytest -q packages/python/tests/test_recording_states.py packages/python/tests/test_recording_files.py packages/python/tests/test_record_notebook.py
```

- For discovery, adapter, and lifecycle changes, exercise an external host
  process and custom `HostAdapter` / `HostLauncher` implementations. Verify
  the copied notebook's relative files, the shared native cache path,
  `ClosedDriver` fallback barriers, the built-in adapter binding nothing on
  a host that is not marimo, and process cleanup when acquisition or the
  caller fails.
- For transport changes, include denied grants, replay cursors, cancellation
  of an accepted run, and closing a stream while a response is pending.
- For ordinary inputs and controls, record more than one distinct vector.
  Check the value read at each state and the baseline after success,
  cancellation, or an extension failure. Cancel through an AnyIO scope and
  through asyncio's `Task.cancel()`, which passes AnyIO shields, while
  restoration runs. Race a control write with an author edit to exercise
  both atomic CAS and client-guarded restoration.
- For output or media changes, read a revision-stamped value, record its
  bytes, stop the host, and verify the complete recording. For transforms
  and rules, read live through `read()` and check the problem's path and fix,
  a nondeterministic transform or rule registration, a raising rule before a
  `*/*` fallback, and the refusal of unsupported or uncompilable source before
  any input changes. Include virtual
  files, dependent CSS assets, and a selected cell beside an omitted cell
  with a large output.
- For publication changes, preserve an existing destination when capture
  fails. Check publication warnings at the destination after a successful
  replacement.

The CI matrix provides platform coverage. Use native Windows for changes to
filesystem replacement, directory junctions, or process-tree cleanup.

## Delivery checks

`make docs-build` builds and checks the documented examples and the static
site. For UI changes inspect desktop and narrow layouts, console errors,
state changes, and failed asset requests in a browser.

`make package` installs built artifacts in isolated consumers. Confirm the
installed Python CLI and SDK can open a recording and the packed npm
consumer can select a state and read its verified media. Changes to host
integration should also run with the client and the marimo executable in
separate environments.
