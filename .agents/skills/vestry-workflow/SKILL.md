---
name: vestry-workflow
description: Enforces Vestry-specific work boundaries, validation, closeout, and commit hygiene. Use when working in the Vestry repo, especially for bug fixes, chat/SSE/orchestrator changes, generated API updates, preparing commits, reviewing dirty work, or wrapping up a session.
---

# Vestry Workflow

Use this skill to keep Vestry work reviewable and recoverable. It complements implementation skills such as `diagnose`, `tdd`, `frontend-design`, and `shadcn`; use those for the work itself, then use this for boundaries and closeout.

## Start Of Work

Before changing files, establish the work surface:

```bash
git status --short
git branch --show-current
git log -1 --oneline
```

Classify existing dirty files as:
- Current task
- Pre-existing user/agent work
- Generated artifacts
- Local-only noise

Do not mix unrelated dirty files into the current task. If the task maps to Linear, name the issue in the working summary.

## Scope Rules

Keep each slice narrow enough to review. If a change touches more than 25 non-generated files, plan a split before finalizing.

Prefer these commit boundaries:
- Backend contract or migration
- Generated API contracts
- Frontend integration
- UI polish
- Tests or docs-only cleanup

Generated files should usually be isolated in a commit like:

```text
chore(api): refresh generated contracts for <feature>
```

Do not include `.DS_Store`, local DB dumps, local snapshots, or ad hoc debug logs in task commits.

## Vestry Hot Paths

When touching chat streaming, tool permissions, citations, or artifacts, verify the full chain:

```text
LangGraph node -> Runtime event -> SSE schema -> useAgentAnalyzeStream -> reducer -> history hydration -> renderer
```

When touching structured artifacts or GenUI output, check:
- Tool result returns an explicit answer token or rendering contract.
- Skill output contract does not ask the model to duplicate the same table in Markdown.
- Finalize does not secretly inject duplicate artifact tokens.
- Frontend renderer has coverage for artifact, citation, and Markdown mixed content.

When touching API response schemas, add both:
- Backend response-model validation at the write/read seam.
- Frontend usage or generated-type coverage where the field is rendered.

## Validation

Always run the smallest meaningful checks for the touched layers. Prefer targeted tests over full-suite noise.

Baseline finish commands:

```bash
git diff --stat
git diff --check
```

Backend examples:

```bash
source venv/bin/activate && pytest <targeted tests>
source venv/bin/activate && ruff check <touched python files>
```

Frontend examples:

```bash
cd frontend && npm run test -- <targeted test file>
cd frontend && npx biome check <touched frontend files>
```

If repo-wide lint/build is known to fail from existing backlog, say that clearly and use targeted checks.

## Closeout Template

End substantial work with this shape:

```markdown
Changed:
- Backend:
- Frontend:
- Generated:
- Tests:

Verified:
- ...

Not verified:
- ...

Known unrelated dirty files:
- ...

Restart needed:
- ...
```

For bug fixes, include:
- Root cause
- Regression test
- Why the test seam matches the user-visible failure
- Any pre-existing failures or blocked validation

For reviews, lead with findings and file references before summary.

## Commit Prep

Do not commit unless explicitly asked. When asked to commit only this round:
- Stage only paths for the current slice.
- Keep generated API changes separate unless the user asks for one combined commit.
- Preserve unrelated dirty files.
- Use Conventional Commits subject plus a blank line and `-` bullet body.

If a fix follows from a recent regression, include:

```text
- Regression from: <commit hash or feature name>
```
