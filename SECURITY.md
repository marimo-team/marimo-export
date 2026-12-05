# Security policy

## Supported versions

Security fixes target the latest published marimo-export release and the main
branch. The project will publish a broader support policy when it maintains more
than one release line.

## Report a vulnerability

Do not open a public issue with vulnerability details.

Use GitHub private vulnerability reporting for this repository when it is
available. Otherwise, open a minimal public issue asking the maintainers for a
private reporting path. Do not include technical details, reproduction steps,
credentials, hostnames, logs, screenshots, notebook source, or exported data in
that issue.

Include these details in the private report:

- Affected version or commit.
- The affected boundary, such as notebook execution, host credentials,
  control writes, file reads, directory replacement, recording integrity,
  browser rendering, or package distribution.
- Impact and minimal reproduction steps.
- Any known mitigation.

Never include real secrets. Identify the credential type and location when a
committed or logged credential is involved, then rotate it before sharing more
evidence.

## Trust boundaries

A marimo host executes cells, scratch requests, widget callbacks, and value
formatters with the privileges of its notebook process. An owned host uses a private project copy by
default. The copy shares its computation cache, project environments, and
external link targets with the author. Notebook code can write to them
with the process's filesystem permissions and can use its credentials and
network connections. Run untrusted notebooks in an appropriately isolated environment.
Treat the host discovery record and its editor access token as credentials.

A recording can contain notebook outputs, variable values, widget models,
console text, local assets, and application extension data. Review what the
selected state reveals before publishing it. Withholding a cell's source
does not conceal data the notebook itself displays.

Python and browser readers check a state document or media file against
its declared byte size and SHA-256 digest. Full verification follows all
references in `recording.json`, including extension media. A party that can
replace the manifest can replace both the bytes and their expected digests.
Applications must authenticate the publisher and delivery origin. Serve
browser applications over HTTPS and apply the application's rendering
policy before interpreting active HTML, SVG, or JavaScript.

Read [Integrity and trust](docs/concepts/integrity-and-trust.md) for the
public model and [Architecture](development_docs/architecture.md#trust-boundaries)
for internal ownership.
