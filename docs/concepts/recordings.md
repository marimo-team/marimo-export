---
title: "Recordings"
description: "How recording.json, state documents, SHA-256 media files, and application extensions fit together."
---

# Recordings

What files live inside a **recording** directory, and how do readers open them
with no server? One JSON manifest indexes per-state JSON documents and a shared
pool of hash-named media files.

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

## What is in the manifest and state documents

The **manifest** (`recording.json`) stores format version `1`, provenance
(including SHA-256 digests of session `rules`), host catalog snapshot, `outputs`
selection, `inputs` map (`"control"` or `"ordinary"`), `default` alias,
manifest-level `extensions`, and the state table mapping aliases and input
vectors to state documents.

Each **state document** (`states/<sha256>.json`) stores one state's **notebook
snapshot** (ordered host events, control bindings, optional **widget snapshot**),
named reads, recorded read problems, logical notebook files, and state-level
extensions.

## Why files are named by SHA-256 hash

Naming every state document and media file by the lowercase
[SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) hash of its bytes
gives two guarantees:

- **Deduplication**: identical bytes across states, reads, files, or extensions
  store once under `media/<sha256>`.
- **Tamper detection**: every reference declares `sha256` and exact byte `size`,
  so readers reject missing, truncated, or altered files.

## Extensions

An **extension** attaches application-owned portable JSON `data` and verified
`media` under a dotted namespace (like `org.example.report`) on the manifest or
a state. Extension media live in `media/<sha256>` and are verified even by
readers that ignore the namespace.

## Lazy verification vs full verification

Opening a recording checks only `recording.json`. Selecting a state verifies
that state document, and `state.read()`, `state.file()`, or `extension.media()`
verifies the requested media file. Call `recording.verify()` or
`marimo-export verify` to check every referenced file up front.

Next: [Hosts, caching, and adapters](./hosts-and-adapters).
