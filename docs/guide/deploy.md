---
title: "Deploy a recording"
description: "Publish a complete recording directory with consistent media paths and access controls."
---

# Deploy a recording

Publish the complete recording directory beside your application. For a site
mounted at `/reports/`, serve the application and its recording in the same directory.

```text
reports/
  index.html
  recording/
    recording.json
    states/<sha256>.json
    media/<sha256>
```

Open `./recording/` relative to the page so the application also works under
a deployment prefix. The manifest contains digest references to its files.
Host these as ordinary static files with byte-preserving responses. Use HTTPS
and configure [CORS](https://developer.mozilla.org/en-US/docs/Web/HTTP/CORS)
when the page fetches the recording from another origin.

Before deployment, run `marimo-export verify PATH` on the directory to
verify the referenced files. Upload the media and state documents before
publishing the manifest, or publish the complete directory atomically.
If clients may still hold an older manifest, keep its files available during
the transition. Content-addressed files can be cached for a long time.
Set the caching policy on `recording.json` according to how quickly readers
should see a new recording.

When serving sensitive results, enforce access controls on the manifest,
state documents, and media. [Verification and trust](../concepts/integrity-and-trust)
describes the distinction between file integrity and publisher identity.
