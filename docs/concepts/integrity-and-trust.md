---
title: "Verification and trust"
description: "Verify recorded bytes against SHA-256 digests and understand host, publisher, and renderer trust boundaries."
---

# Verification and trust

Verify every state document and media file in a recording before distributing it:

```bash
uv run marimo-export verify dist/report
# Verified 2 states at .../dist/report (default weekly).
```

`verify` opens `recording.json`, follows every reference to state documents, named reads, notebook files, and extension media, and checks each file's exact byte length and [SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) (cryptographic hash) digest. Any missing file, changed byte, or schema violation fails verification. See [Recording format](../reference/recording#byte-budgets) for byte budgets and validation rules.

## Trust the notebook host

Recording runs Python with the environment, filesystem, and network permissions available to the host process. An owned host's private copy protects the authored notebook from recording edits, while notebook code still runs with normal process permissions (including properties, transforms, rules, and renderers invoked during a read). Run only trusted notebooks in an environment scoped to their required access.

Cell source is withheld by default (`include_code=False`). Cell outputs, variable previews, console entries, notebook files, and widget snapshots can still contain sensitive values. Review recorded results before publishing them. Setting `outputs: []` omits cell outputs and console items while keeping structural notebook records and named reads. Host access controls govern which operations and values the recorder can read.

## Trust the publisher and renderer

A SHA-256 digest proves that state documents and media files match the manifest you received. An attacker who can replace both the manifest and its referenced files can serve a different, internally consistent recording. Serve recordings over HTTPS from a trusted origin and apply access controls across `recording.json`, `states/`, and `media/` for private data. See [CI snapshots and deployment](../guide/deploy).

Opening and verifying a recording parses JSON and reads bytes without executing notebook code. Rendering HTML, SVG, scripts, or widget modules grants that content the authority your application gives its DOM. Assign decoded plain text to `textContent`, and isolate untrusted HTML or interactive content inside a sandboxed rendering surface.

Related: [Recordings](./recordings) and [Recording format](../reference/recording#byte-budgets).
