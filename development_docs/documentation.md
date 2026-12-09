# Documentation system

The public docset maps a reader's current state to one observable product
result. Contributor documentation records ownership, lifecycle, compatibility,
validation, and release mechanics needed to keep that public contract true.

## Source ownership

The root README and package READMEs (`packages/python/README.md`,
`packages/js/README.md`) introduce the recording workflow and installation
commands. `docs/concepts/` defines the canonical mental model and glossary
(`docs/concepts/glossary.md`). `docs/guide/` walks through notebook,
live-host, browser, CI, deployment, and troubleshooting tasks.
`docs/reference/` specifies the CLI, recording plan, Python API, recorder,
host client, values, browser API, recording format, portable JSON, read
program, and compatibility contracts. `examples/*/README.md` document the
runnable examples, and `skills/` holds the bundled agent skill
(`notebook-to-static-app`) and its workflow references. The
[recording specification](../protocols/recording/README.md),
[export operation specification](../protocols/operation/README.md), and their
fixtures define the interchange formats.

[Architecture](architecture.md) describes code ownership and lifetimes.
[Design proposals](proposals/README.md) address capabilities that require
coordination with the upstream host.

## VitePress runtime

`apps/docs` uses the VitePress version declared in the pnpm catalog and
lockfile.
`.vitepress/config.ts` owns site configuration. `navigation.ts` is the typed
route manifest. The directly executed TypeScript checks stay within Node's
erasable syntax and run on the workspace's declared Node runtime.

The pinned VitePress release requires an absolute deployment base. GitHub Pages
supplies that base through `BASE_PATH`, while `publicPath()` prefixes head assets
that VitePress emits verbatim. Themeable hero and navigation images use
root-absolute paths because VitePress applies the configured base to them.

The accessibility enhancer supplies dialog inertness, focus restoration,
mobile-navigation containment, and sidebar keyboard behavior for this pinned
release. Keep it until a VitePress upgrade is verified against the same desktop,
narrow, search, and keyboard checks.

Explanatory flows and file layouts use Mermaid fences in authored Markdown.
The docs workspace pins `mermaid` and `vitepress-mermaid-renderer`. The theme
renders each fence with strict security settings, updates its colors with the
VitePress theme, and exposes zoom, reset, source-copy, and fullscreen controls
on wider screens. Narrow layouts omit the overlay controls so they do not cover
diagram nodes. Keep commands, terminal output, schemas, hashes, and formulas in
literal code fences. Markdown and LLM bundles retain the Mermaid source as text.

## Reader-state navigation

The public structure supports five sections:

```mermaid
flowchart LR
    introduction[Introduction] --> concepts[Concepts]
    concepts --> guides[Guides]
    guides --> examples[Examples]
    guides --> reference[Reference]
```

`apps/docs/navigation.ts` is the canonical route manifest. It drives top
navigation, the main `/` sidebar (`Introduction`, `Concepts`, `Guides`,
`Examples`, and a link to `Reference`), the grouped `/reference/` sidebar
(`Reference`, `CLI and plans`, `Python API`, and `Browser and formats`), and
the flat LLM text bundle. The companion check maps every route to one Markdown
file, rejects duplicates, and rejects unlisted pages.

Add a page only when it owns one stable reader task, concept, integration, or
reference contract. Update the route manifest in the same change.

## Checking claims and examples

Check Python signatures and CLI flags against the installed package.
Check TypeScript declarations in a packed consumer. For format changes,
run both readers against the shared recording fixtures before describing
the new behavior. For changes to host claims, observe the granted
operation and its result through a live client.

`vp run docs:examples` produces the application examples for the site.
`apps/docs/scripts/build-examples.ts` owns the example build commands
and publication paths. Each static example must open its recording and
load its media from the deployed path. After changing an example's
notebook, recording plan, application, or dependency inputs, rebuild it before
checking the rendered page.

`vp run docs:build`, `vp run build`, and `vp run ready` build the examples
before rendering the documentation. The final site check verifies routes,
metadata, notebook pages, and application bundles. GitHub Pages publishes
`apps/docs/.vitepress/dist` as a static site.

## Validate delivery

Run:

```bash
node apps/docs/scripts/check-navigation.ts
vp run docs:build
vp run docs:dev
```

[Portless](https://portless.sh/) assigns the VitePress server an available port
and exposes it at `https://docs.marimo-export.localhost/`. The fixed hostname has
one active owner, so stop another marimo-export documentation server before
starting this command in a different worktree. On its first HTTPS run, Portless
may request local administrator access to bind port 443 and trust its local
certificate authority.

The development server uses an empty deployment base.

In the browser, check:

- introduction, concept, guide, example, and reference routes
- local search for canonical project nouns and public API names
- desktop and narrow layouts
- light and dark themes
- keyboard navigation and visible focus
- code copy controls, tables, diagrams, and callouts
- per-page Markdown, `llms.txt`, and `llms-full.txt`
- console errors, failed requests, local links, and fragments

Build with the production base path before Pages deployment. Generated
VitePress output remains untracked.
