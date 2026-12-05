---
layout: home
title: "marimo-export: Export marimo notebook results."
titleTemplate: false
description: Run a marimo notebook over chosen inputs once and save the results as static files. Python and browser apps open them later with no notebook server.

hero:
  text: Export marimo notebook results.
  tagline: Run a marimo notebook over chosen inputs once and save the results as static files. Python and browser apps open them later with no notebook server.
  image:
    light: /brand/marimo-export-lockup-stacked-light.svg
    dark: /brand/marimo-export-lockup-stacked-dark.svg
    alt: marimo-export
  actions:
    - theme: brand
      text: Get started
      link: ./guide/getting-started
    - theme: alt
      text: Overview
      link: ./overview
    - theme: alt
      text: How it works
      link: ./how-it-works

features:
  - title: Pick your states
    icon:
      light: /feature-icons/route-light.svg
      dark: /feature-icons/route-dark.svg
      alt: ""
      width: "24"
      height: "24"
      wrap: true
    details: Name preset input values or expand a matrix. Matching input combinations share one recorded state.
    link: ./guide/choose-states
    linkText: Choose states
  - title: Extract typed data
    icon:
      light: /feature-icons/braces-light.svg
      dark: /feature-icons/braces-dark.svg
      alt: ""
      width: "24"
      height: "24"
      wrap: true
    details: Keep cell outputs or extract variables as JSON, Apache Arrow, SVG, PNG, PDF, or display form.
    link: ./guide/read-values
    linkText: Read values
  - title: Ship static files
    icon:
      light: /feature-icons/shield-check-light.svg
      dark: /feature-icons/shield-check-dark.svg
      alt: ""
      width: "24"
      height: "24"
      wrap: true
    details: Open verified, hash-addressed files in Python or a browser after the notebook server exits.
    link: ./guide/browser-applications
    linkText: Browser apps
---

## Compare the notebook and the static app

Switch tabs below to compare the authored [marimo](https://marimo.io/) notebook
with a static browser app reading five recorded states from disk. The browser
runs zero Python and loads no WebAssembly runtime.

<StaticApp compact />

Next: read the [overview](./overview) to see when a recording fits, or walk through one end to end in [How marimo-export works](./how-it-works).
