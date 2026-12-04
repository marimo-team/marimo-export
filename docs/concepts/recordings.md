---
title: "Recordings"
description: "How recording.json, state documents, SHA-256 media files, and application extensions fit together."
---

# Recordings

A **recording** is a directory of static files. One JSON manifest points to a
JSON document per state, and the states share media files named by hash.

```text
dist/report/
├── recording.json
├── states/
│   ├── 4b7c...json
│   └── 9d1e...json
└── media/
    ├── 2a4f...
    └── 7347...
```

```mermaid
flowchart LR
  manifest["recording.json (manifest)"] --> state["states/<sha256>.json (state document)"]
  manifest --> extManifest["media/<sha256> (manifest extensions)"]
  state --> reads["media/<sha256> (named reads)"]
  state --> files["media/<sha256> (notebook files)"]
  state --> extState["media/<sha256> (state extensions)"]
```

## What does each file hold?

- The **manifest** (`recording.json`) holds format version `1`, the state table
  mapping aliases and input vectors to state documents, the `default` alias, the
  `inputs` map (`"control"` or `"ordinary"`), the `outputs` selection,
  provenance (including SHA-256 digests of session `rules`), a host catalog
  snapshot, and manifest-level `extensions`.
- A **state document** (`states/<sha256>.json`) holds one state's **notebook
  snapshot** (ordered host events, control bindings, optional **widget
  snapshot**), named reads, recorded read problems, notebook files, and
  state-level extensions.

## Why are files named by their SHA-256 hash?

Every state document and media file is named by the lowercase
[SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) hash of its bytes.

- Identical bytes across states, reads, files, or extensions are stored once
  under `media/<sha256>`.
- Every reference declares `sha256` and exact byte `size`, so readers reject
  missing, truncated, or altered files.

## What is an extension?

An **extension** attaches portable JSON `data` and verified `media` that your
application owns to the manifest or a state, under a dotted namespace such as
`org.example.report`. Extension media live in `media/<sha256>`, and readers
verify them even when they ignore the namespace.

## When are files verified?

Opening a recording checks only `recording.json`. Selecting a state verifies that state document, and
`state.read()`, `state.file()`, or `extension.media()` verifies the media file it
returns. Call `recording.verify()` or `marimo-export verify` to check every
referenced file up front.

Next: [Hosts, caching, and adapters](./hosts-and-adapters).
