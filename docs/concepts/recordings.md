---
title: "Recordings"
description: "How recording.json, state documents, SHA-256 media files, and application extensions fit together."
---

# Recordings

A **recording** is a self-contained directory that Python and browser readers open after the host exits. Serving or copying that directory is all it takes to ship selected states of a notebook.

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

Opening `dist/report/` reads `recording.json` first and loads each state document and media file on demand:

```mermaid
flowchart LR
  manifest["recording.json (manifest)"] --> state["states/<sha256>.json (state document)"]
  manifest --> extManifest["media/<sha256> (manifest extensions)"]
  state --> reads["media/<sha256> (named reads)"]
  state --> files["media/<sha256> (notebook files)"]
  state --> extState["media/<sha256> (state extensions)"]
```

## Manifest and state documents

The **manifest** (`recording.json`) is the top-level JSON index. It records format version `1`, notebook provenance (including the SHA-256 identities of any session `rules`), a sanitized host catalog snapshot, the declared `outputs` selection, the `inputs` map (`"control"` or `"ordinary"`), the `default` state alias, manifest-level `extensions`, and every state entry mapping aliases and complete input vectors to a **state document** reference.

Each **state document** (`states/<sha256>.json`) stores one state's **notebook snapshot** (ordered host events, control bindings, and optional **widget snapshot**), its named reads, any recorded read problems, referenced logical notebook files, and state-level extensions.

## SHA-256 content addressing

Every state document and media file is named by the lowercase [SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) (cryptographic hash) digest of its exact bytes. Content addressing gives a recording two properties:

- **Deduplication**: Identical bytes shared across states, reads, notebook files, or extensions are stored once under `media/<sha256>`.
- **Tamper detection**: Every reference records both `sha256` and exact byte `size`. Readers hash each loaded file and reject any missing, truncated, or modified bytes with an integrity error.

## Extensions

An **extension** lets an application attach its own portable JSON `data` and verified `media` under a dotted namespace (such as `org.example.report`) on either the manifest or an individual state. Extension media live in `media/<sha256>` and join the verified recording closure. Readers that do not recognize a namespace leave it untouched while still verifying its media.

## Lazy verification vs full verification

Opening a recording reads and validates only `recording.json`. Selecting a state verifies that state's document, and calling `state.read()`, `state.file()`, or `extension.media()` verifies the exact media file requested. To check every referenced state document and media file up front (including extension media), call `recording.verify()` or run `marimo-export verify`.

Next: review trust boundaries in [Verification and trust](./integrity-and-trust), check budgets and layout in [Recording format](../reference/recording), or inspect the shared JSON rules in [Portable JSON](../reference/portable-json).
