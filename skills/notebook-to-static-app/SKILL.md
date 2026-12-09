---
name: notebook-to-static-app
description: Build a static web application that reads a finite recording of a marimo notebook. Use when a user wants notebook results, selected inputs, charts, or tables in a deployable page that runs entirely in the browser.
---

# Notebook to Static App

Record the notebook states the audience needs, then design a page around the
decisions those results support. The scaffold creates a [Vite](https://vite.dev/)
web project and a Python environment for the notebook command.

1. Read the notebook and identify its intended audience, controls and displayed
   results. Keep the authored notebook and its relative file dependencies in
   place. Set the app directory outside the notebook's folder.
2. [Create the workspace](references/workflow.md). Install the notebook's
   libraries there. The generated project declares marimo and the version of
   marimo-export that supplied this skill.
3. Inspect cells, variables and controls. Choose named input states or a finite
   matrix, displayed cell IDs and any named variable reads. Start with a small
   plan and run `record` and `verify` before expanding it.
4. [Open the recording in TypeScript](references/contracts.md). The generated
   page can switch recorded states and show text, static HTML and named reads.
   Customize it to show the user's metrics, comparisons and actions. Choose the
   media type each display needs and install its decoder in the app.
5. Build and serve the app. Exercise every offered state and a rapid sequence
   of changes. Inspect errors, missing assets, and the layout on small and
   large screens. The deployed page reads the published recording directory.

Recording executes the notebook in its Python environment. Inspect its code
before running it. Review saved outputs, variables and media before publication:
the web server serves those data to the page's readers.
