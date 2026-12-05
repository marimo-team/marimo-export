---
layout: home
title: "marimo-export: Record a marimo notebook."
titleTemplate: false
description: Select input states, cell outputs, and named reads from a marimo notebook. Publish a verified static recording for Python and browser applications.

hero:
  text: Record a marimo notebook.
  tagline: Select input states, cell outputs, and named reads from a marimo notebook. Publish a verified static recording for Python and browser applications.
  image:
    light: /brand/marimo-export-lockup-stacked-light.svg
    dark: /brand/marimo-export-lockup-stacked-dark.svg
    alt: marimo-export
  actions:
    - theme: brand
      text: Get started
      link: ./guide/getting-started
    - theme: alt
      text: What is marimo-export?
      link: ./overview
    - theme: alt
      text: When to use it
      link: ./why

features:
  - title: Select states
    icon:
      light: /feature-icons/route-light.svg
      dark: /feature-icons/route-dark.svg
      alt: ""
      width: "24"
      height: "24"
      wrap: true
    details: Name the input vectors available to every consumer through state rows and matrices.
    link: ./concepts/states-and-inputs
    linkText: States and inputs
  - title: Read typed values
    icon:
      light: /feature-icons/braces-light.svg
      dark: /feature-icons/braces-dark.svg
      alt: ""
      width: "24"
      height: "24"
      wrap: true
    details: Capture cell outputs and named reads as JSON, Arrow, SVG, PNG, PDF, or display form.
    link: ./concepts/outputs-and-representations
    linkText: Reads and representations
  - title: Verify static files
    icon:
      light: /feature-icons/shield-check-light.svg
      dark: /feature-icons/shield-check-dark.svg
      alt: ""
      width: "24"
      height: "24"
      wrap: true
    details: Open a content-addressed recording in Python or in a browser after the host exits.
    link: ./concepts/recordings
    linkText: Recordings
---

## Notebook and exported app

Switch tabs below to compare the authored [marimo](https://marimo.io/) notebook
with a static browser app reading five recorded states from verified files, with
no Python or WebAssembly runtime in the browser.

<StaticApp compact />

[How marimo-export works](./how-it-works) follows one recording through the host
protocol, the files on disk, and the browser reader.
