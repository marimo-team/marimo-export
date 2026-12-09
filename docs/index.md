---
layout: home
title: "marimo-export: Record a marimo notebook."
titleTemplate: false
description: Choose input states, cell outputs, and named values. Publish a notebook recording that applications can read as static files.

hero:
  text: Record a marimo notebook.
  tagline: Choose input states, cell outputs, and named values. Publish a notebook recording that applications can read as static files.
  image:
    light: /brand/marimo-export-lockup-stacked-light.svg
    dark: /brand/marimo-export-lockup-stacked-dark.svg
    alt: marimo-export
  actions:
    - theme: brand
      text: Get started
      link: ./guide/getting-started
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
    details: Name the notebook input combinations available to every consumer.
    link: ./concepts/states-and-inputs
    linkText: States
  - title: Publish outputs
    icon:
      light: /feature-icons/braces-light.svg
      dark: /feature-icons/braces-dark.svg
      alt: ""
      width: "24"
      height: "24"
      wrap: true
    details: Expose structured data, rendered output, files, tables, charts, and widgets under stable names.
    link: ./concepts/outputs-and-representations
    linkText: Outputs
  - title: Read static files
    icon:
      light: /feature-icons/shield-check-light.svg
      dark: /feature-icons/shield-check-dark.svg
      alt: ""
      width: "24"
      height: "24"
      wrap: true
    details: Open a verified recording in Python or in a browser.
    link: ./reference/recording
    linkText: Read a recording
---

## Notebook and exported app

Switch between the original [marimo](https://marimo.io/) notebook and a browser
application built from five recorded states. The application reads static files
and starts no Python or WebAssembly runtime.

<StaticApp compact />
