---
name: notebook-to-static-app
description: Build a static web application that reads a finite recording of a marimo notebook. Use when a user wants notebook states, controls, charts, or tables in a deployable page that runs entirely in the browser.
---

# Notebook to Static App

Record the states the audience needs, then build a static browser page around
those results. The bundled scaffold creates a [Vite](https://vite.dev/) web
project and a Python environment for running the notebook on an owned host.

1. Read the notebook and identify its audience, controls, ordinary inputs, and
   displayed results. Keep the authored notebook and its relative file
   dependencies in place, and create the app directory outside the notebook's
   folder.
2. [Create the workspace](references/workflow.md). Install the notebook's
   dependencies there. The scaffold declares `marimo` and the matching version
   of `marimo-export`.
3. Inspect cells, variables, and controls. Write a recording plan with state
   rows or a finite matrix, selected cell output IDs, and named reads. Start
   with a small plan and run `record` and `verify` before expanding it.
4. [Open the recording in TypeScript](references/contracts.md). The generated
   page switches states and renders text, static HTML, and named reads.
   Customize it to present the user's metrics, tables, and charts. Pick the
   media type each view needs (or display form when appropriate) and install
   the matching browser decoder.
5. Build and serve the app. Exercise every state alias and rapid state
   switches. Check for errors, missing assets, and responsive layout on small
   and large screens. Deploy the built site together with the verified
   recording.

Recording executes the notebook in its Python environment. Review the notebook
code before running it, and review every saved cell output, console entry,
named read, widget snapshot, and media file before publication because static
hosting serves those bytes to every reader.
