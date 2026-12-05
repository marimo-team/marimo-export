---
title: "Verification and trust"
description: "Verify the recorded bytes and control what notebook content runs in your application."
---

# Verification and trust

Run `marimo-export verify dist/report` before distributing a recording.
The reader opens `recording.json` and follows its references to state
documents and media, including media used by extensions. It checks
each referenced file's length and [SHA-256](https://csrc.nist.gov/pubs/fips/180-4/upd1/final)
content digest. A missing file, changed byte, or invalid record fails
verification. See the [format reference](../reference/recording) for byte
budgets and schema checks.

## Trust the notebook host

Recording executes Python with the environment, files, and network available
to the notebook process. A private copy protects the authored notebook from
recording edits. Notebook code can still use its normal Python permissions,
including when a read invokes a property or renderer. Use a trusted notebook
and choose the environment in which it runs.

Cell source is withheld by default. A rendered output, variable preview,
console entry, file, or widget model may itself include sensitive data.
Review the results that will be published. `outputs: []` omits displayed
outputs and console items but retains notebook structure and variable records.
A host's access controls determine what the recorder can retrieve.

## Trust the publisher and renderer

A content digest checks media against the manifest you received. An attacker
who can replace the manifest and the files can provide a different,
internally consistent recording. Distribute recordings through a trusted
origin and protect access to private recordings.

Opening and verifying a recording parses records and reads bytes. Rendering
HTML, SVG, scripts, or widget modules gives that content the authority your
application permits. To display a summary as text, assign its decoded value
to `textContent`. Use an appropriate isolated rendering surface for interactive
content from a different trust domain.
