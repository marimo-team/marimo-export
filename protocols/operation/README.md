# Export operation v1

Use [`operation.v1.json`](operation.v1.json) to validate progress snapshots
returned by `ExportSnapshot.wire()` and newline-delimited JSON event lines
emitted by `marimo-export record --events` or `marimo-export capture --events`.
The schema uses [JSON Schema 2020-12](https://json-schema.org/draft/2020-12)
for snapshots and `#/$defs/event` for CLI event lines.

[`fixtures/record.jsonl`](fixtures/record.jsonl) is the event stream of the
quickstart recording with two states. Every line validates as an event.

## Reading a stream

- `export_id` is the same on every line, and `sequence` starts at 0 for the
  `created` snapshot. A reader that falls behind receives the newest
  snapshot, so `sequence` can skip values. The latest snapshot holds the
  full operation state.
- Exactly one snapshot has `outcome` set to `succeeded`, `failed`, or
  `cancelled`, with `kind` set to `finished`. It arrives last, after
  restoration and cleanup.
- The terminal event adds `result` on success and `error.code` otherwise.
  Codes are machine-readable and never carry host or notebook text. Use
  `--json` or the Python exception for the diagnostic message.
- `state` names the alias of the state the recorder is applying and
  capturing. It returns to null when that state is staged, and stays set
  when the export stops during the state.

Version 1 grows by adding fields, and readers ignore fields they do not
recognize. A new value for an existing enumerated field, or a changed field
meaning, gets a new `version`.

## Validity cases

[`cases.json`](cases.json) groups rejected events under `cases` and accepted
events under `valid`. Each case selects a line of the fixture by index,
counting from the end when negative, sets the top-level fields in `merge`,
and deletes the fields in `remove`.
