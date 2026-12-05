---
title: "Verification and trust"
description: "What SHA-256 verification proves, what notebook hosts can access, and where hosting and rendering trust boundaries sit."
---

# Verification and trust

`marimo-export verify` proves that every file a recording references matches
`recording.json` byte for byte. What the notebook can reach while it records,
who can fetch the files, and how your page renders them stay with you.

```bash
uv run marimo-export verify dist/report
# Verified 2 states at .../dist/report (default weekly).
```

## What does verification prove?

`verify` follows every reference in `recording.json` to state documents, named
reads, notebook files, and extension media, checking byte length and
[SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final) digest. Any missing
file, modified byte, or schema violation fails. See
[Recording format](../reference/recording#byte-budgets).

An attacker who can swap the manifest and its files can serve a different valid
recording, so host recordings over HTTPS from a trusted origin and apply the
same access rules to `recording.json`, `states/`, and `media/`.

## What can the notebook reach while it records?

Recording runs notebook code, transforms, rules, and renderers with the host
process's filesystem, environment, and network permissions. Record only trusted
notebooks in an environment scoped to what they need.

Cell source is omitted by default (`include_code=False`). Cell outputs, console
logs, variable previews, files, and widget snapshots can still hold sensitive
values. Review them before publishing, or set `outputs: []` to keep only
structure and the named reads you list.

## What can recorded content do in my page?

Opening and verifying a recording runs no notebook code. Rendering decoded HTML,
SVG, scripts, or widgets gives that content the DOM privileges your page has.
Use `textContent` for plain text and sandbox HTML you do not trust.

Next: [Glossary](./glossary).
