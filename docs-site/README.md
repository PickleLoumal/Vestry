# Vestry documentation site

The public operating guides live in `content/docs/`. Learn lessons are a separate collection; current Docs search and Markdown/LLM exports do not include them.

Use [DOCS-COVERAGE.md](DOCS-COVERAGE.md) for the current content baseline and area ownership. The [58-round reconciliation](../artifacts/docs-site-content-reconciliation-20261006/REPORT.md) maps all existing review findings to their guides and distinguishes content corrections from unchanged product limitations.

## Maintain a guide

Read the finding and current feature source, then update the entry point, supported inputs, result, and recovery behavior. UI capability and API capability can differ. Keep release history dated; do not turn an old release note into a current procedure or claim that a package version proves deployment.

Preserve frontmatter, shared MDX components, route targets, and linked headings. Set `lastUpdated: YYYY-MM-DD` when the content changes; the footer uses this explicit editorial date rather than the checkout or deployment timestamp. Check dependent guides for repeated promises. Keep implementation audit evidence in `artifacts/`; the public guide should explain what a user can do and what its result means.

## Local commands

Run these from `docs-site/` with dependencies installed:

```bash
npm run dev
npm run types:check
npm run test:unit
npm run lint
```

`types:check` generates React Router/Fumadocs types and checks TypeScript. MDX compilation and link checks establish content structure; neither proves rendered behavior. Production builds and deployment have separate authorization and validation boundaries under the repository workflow.

## Validate a publication

After an authorized production build, check every rendered Docs guide and Learn lesson, route, anchor, sidebar entry, asset, current-page navigation state, and Docs editorial date:

```bash
python3 scripts/check_site.py --output /tmp/vestry-docs-links.json
```

Start the built site with `PORT=4178 npm start`. The launcher resolves the generated server bundle, including the Vercel preset’s nested runtime directory. Then validate the running build or public deployment, including search, all per-page Markdown exports, full exports, preview images and 404 responses:

```bash
python3 scripts/check_site.py --base-url http://localhost:4178 --output /tmp/vestry-docs-http.json
python3 scripts/check_site.py --base-url https://vestry-docs.vercel.app --output /tmp/vestry-docs-production.json
```

The public hostname is `vestry-docs.vercel.app`. Team-scoped deployment aliases can have Vercel authentication and are not substitutes for the public read-back. Deploy only the documentation project and required shared welcome assets; never include repository secrets, local databases, or unrelated artifacts. Record the source hashes for uncommitted documentation updates. Local success is not proof of deployment, and HTTP acceptance is not interactive visual acceptance.

## Search and optional browser state

Search highlights mount inside loaded MDX content so the effect follows document readiness. The current same-tab selection stays in memory, with validated session storage as an optional reload aid. Sidebar width is also an optional preference: denied storage must not break resizing. `npm run test:unit` uses Node 24+ built-in TypeScript stripping and tests blocked getters, storage failures, invalid selections, permitted destinations, and original Unicode match offsets without extra test dependencies.

The publication checker includes all Learn lessons and negative Learn URLs. Docs search and Markdown/LLM exports intentionally remain Docs-only; adding a lesson does not add it to those indexes.
