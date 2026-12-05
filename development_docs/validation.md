# Validation

Run `make check` for the local gate. It includes Python and TypeScript
checks, example and documentation builds, and isolated package consumers.
Use a narrower check while developing each recording boundary.

## Python and browser readers

The [shared report fixture](../protocols/recording/fixtures/report/) contains
a portable recording. Both readers must return `42` for its weekly
`total` read, select the fortnight state by its complete inputs, and check
the media referenced by extensions. The
[validity cases](../protocols/recording/cases.json) exercise the two
implementations against the same wire mutations.

```sh
uv run --group test pytest -q packages/python/tests/test_recording_reader.py
pnpm --filter @marimo-team/marimo-export test
pnpm --filter @marimo-team/portable-json test
```

Exercise unknown aliases, mismatched control values, rejected output
ownership, modified state bytes, missing media, conflicting sizes, and a
caller-raised byte limit. Include `outputs=[]` when a named read should
remain available independently of the displayed cell outputs.

## Live hosts and recording

```sh
uv run --group test pytest -q packages/python/tests/test_host_wire.py packages/python/tests/test_host_lifecycle.py
uv run --group test pytest -q packages/python/tests/test_host_values.py packages/python/tests/test_host_widgets.py
uv run --group test pytest -q packages/python/tests/test_recording_states.py packages/python/tests/test_recording_files.py packages/python/tests/test_record_notebook.py
```

- For discovery and lifecycle changes, exercise an external marimo process.
  Verify the copied notebook's relative files, the shared native cache
  path, and process cleanup when acquisition or the caller fails.
- For transport changes, include denied grants, replay cursors, cancellation
  of an accepted run, and closing a stream while a response is pending.
- For ordinary inputs and controls, record more than one distinct vector.
  Check the value read at each state and the baseline after success,
  cancellation, or an extension failure. Race a control write with an author
  edit to exercise the restoration guard.
- For output or media changes, read a revision-stamped value, record its
  bytes, stop the host, and verify the complete recording. Include virtual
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
consumer can resolve a state and read its bytes. Changes to host
integration should also run with the client and the marimo executable in
separate environments.
