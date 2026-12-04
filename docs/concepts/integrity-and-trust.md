---
title: "Verification and trust"
description: "What SHA-256 verification proves, what notebook hosts can access, and where hosting and rendering trust boundaries sit."
---

# Verification and trust

What does `marimo-export verify` prove, and what still needs your trust?
Verification proves every referenced file matches `recording.json` byte for
byte, while execution access, hosting security, and HTML rendering remain your
responsibility.

```bash
uv run marimo-export verify dist/report
# Verified 2 states at .../dist/report (default weekly).
```

`verify` follows every reference in `recording.json` to state documents, named
reads, notebook files, and extension media, checking byte length and
[SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) digests. Any missing
file, modified byte, or schema violation fails. See
[Recording format](../reference/recording#byte-budgets).

## What the notebook host can access

Recording executes notebook code, transforms, rules, and renderers with the host
process's filesystem, environment, and network permissions. Record only trusted
notebooks in an environment scoped to what they need.

Cell source is omitted by default (`include_code=False`), yet cell outputs,
console logs, variable previews, files, and widget snapshots can still hold
sensitive values. Review recorded outputs before publishing, or set
`outputs: []` to keep only structure and explicit named reads.

## What verification proves (and what stays with hosting and rendering)

SHA-256 hashes prove `states/` and `media/` match the `recording.json` you
received. An attacker who can swap both the manifest and its files can serve a
different valid recording, so host recordings over HTTPS from a trusted origin
and apply the same auth rules across `recording.json`, `states/`, and `media/`.

Opening and verifying a recording executes zero notebook code. Rendering decoded
HTML, SVG, scripts, or widgets grants whatever DOM privileges your page has: use
`textContent` for plain text and sandbox untrusted HTML.

Next: [Glossary](./glossary).
