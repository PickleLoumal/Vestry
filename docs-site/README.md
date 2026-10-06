# Vestry documentation site

The public operating guides live in `content/docs/`. Learn lessons are a separate collection; current Docs search and Markdown/LLM exports do not include them.

Use [DOCS-COVERAGE.md](DOCS-COVERAGE.md) for the current content baseline and area ownership. The [58-round reconciliation](../artifacts/docs-site-content-reconciliation-20261006/REPORT.md) maps all existing review findings to their guides and distinguishes content corrections from unchanged product limitations.

## Maintain a guide

Read the finding and current feature source, then update the entry point, supported inputs, result, and recovery behavior. UI capability and API capability can differ. Keep release history dated; do not turn an old release note into a current procedure or claim that a package version proves deployment.

Preserve frontmatter, shared MDX components, route targets, and linked headings. Check dependent guides for repeated promises. Keep implementation audit evidence in `artifacts/`; the public guide should explain what a user can do and what its result means.

## Local commands

Run these from `docs-site/` with dependencies installed:

```bash
npm run dev
npm run types:check
npm run lint
```

`types:check` generates React Router/Fumadocs types and checks TypeScript. MDX compilation and link checks establish content structure; neither proves rendered behavior. Production builds and deployment have separate authorization and validation boundaries under the repository workflow.
