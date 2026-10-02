# Workflow audit — 2026-09-05

Maintenance evidence, not an execution prerequisite. Scope: the 13 original
vestry-workflow files and their linked repository contracts. This change tunes
the coding skill for GPT-6 Astra; it does not migrate Vestry's product providers,
change host reasoning settings, or establish a measured model-speed improvement.

## Official basis

The fetched [GPT-6 Astra guidance](https://developers.openai.com/api/docs/guides/latest-model?model=gpt-6-astra)
identifies sensitivity to skill instructions, unnecessary clarification pauses,
verbose formatting, delegation behavior, and excessive testing as tuning areas.
The changes here favor session-aware autonomy, explicit precedence, concise
communication, and proportional verification. Delegation stays subject to host
and user instructions rather than becoming a universal requirement.

The official [Build skills guide](https://learn.chatgpt.com/docs/build-skills)
describes progressive disclosure and concise trigger descriptions. This skill
therefore keeps the entry contract small and routes to relevant companions.

These sources inform prompt design. Repository-specific choices below are local
engineering decisions, not official claims about Vestry or proof of performance.
API caching, async calls, and effort parameters require host/API implementation;
writing them into a skill would not activate those capabilities.

## Findings and disposition

| Original surface | Finding | Disposition |
| --- | --- | --- |
| SKILL.md | 481 lines duplicated collaboration, engineering, UI, and closeout; rigid 25-file split | Compact authority/acceptance contract and domain router; slice by ownership |
| collaboration-contract.md | Mandatory for every task; repeated autonomy and fixed report template | Optional 41-line interpretation/handoff reference; main entry owns common rules |
| engineering-method.md | Fixed hypothesis/replay/TDD sequence and research gates applied too broadly | Evidence-driven method; runtime details retained; production experiments isolated in research-evidence.md |
| frontend-design.md | 2,891-line mixed catalog, stale competing decisions, duplicated checklist | Small router plus eight surface references; remove competing legacy instructions |
| chat-runtime.md | Long analysis replay required even for a narrow edit | Require long replay for long-run orchestration; preserve event/resume/compaction invariants |
| citation-provenance.md | Stale WS/SSE label despite WebSocket runtime | Correct transport label; preserve typed provenance and live deterministic verification |
| chat-experience.md | Valid presentation contracts mixed with runtime facts | Retain domain details; load relevant sections only under the entry policy |
| financial-tools.md | Dense but distinct financial scope/unit/approval invariants | Retain; query only relevant sections rather than weakening financial semantics |
| tool-contracts.md | Ten-step procedure repeated producer-to-consumer rules; unconditional codegen | Replace procedure with acceptance boundary; regenerate only affected schemas |
| performance-resilience.md | Useful measured-latency and lifecycle constraints | Retain; no assumption that shorter skill text proves faster runtime TTFT |
| provider-adapters.md | Provider-specific checks could be applied to unrelated provider work | Keep provider isolation; scope live probes to changed protocol paths |
| release-handoff.md | Re-confirmation for ordinary PR detail, pre-authority read ban, hook-bypassing recipe | Allow preparation and existing authority; omit unrelated sensitive data; normal commit path; no implicit issue writes |
| session-precedence.md | Historical timestamps outranked named current contracts | Historical lookup only; remove current-turn authorization expiry and stale publication exceptions |

The old entry and history described whole-answer integrity blocking while the
current CONTEXT.md quantity-binding contract and citation companion described
flagged nonblank publication. The entry no longer duplicates that product policy;
it routes to the named contract, subordinate to current session/AGENTS instructions.
This is an instruction-ownership repair, not an authorization to change runtime
publication behavior. If live task instructions contradict that named contract,
resolve the affected behavior before implementation.

## Source-checked frontend conflicts

- Goals creation: remove the old modal instruction; the Goals index routes to
  `/goals/new`, matching the existing routed-workspace contract.
- Transfer: consolidate on `TransferMoneyPanel` in
  `frontend/src/components/transactions/AccountTransactionCreateForm.tsx`:
  stacked centered amounts, middle account/swap row, no outer border, and
  accessible account labels. Remove the competing bordered section-header form.
- Submit: keep the action on the details pill row; remove the old separate
  footer/minimum-height requirement. Retain the form-specific required-picker
  validation that had been buried in the giant checklist.
- Chat mentions: current `AccountMentionPlugin.tsx` uses grouped
  `CodexCommandMenuItem` rows with CreditCardIcon and account metadata. Remove
  the claim that it must use transaction identity-only VestrySelection rows.
  Committed account pills and previews keep their separate shared owners.
- Circular account identity: remove stale wallet fallback and painted-height
  normalization guidance from adjacent sections; use the recorded September 5
  canonical account-mark contract.
- Automations: reference the shared chat catalog instead of restating a
  GLM-only list that conflicts with the connected model-picker contract.
- Journal filtering: reference the established PeriodSelector/cascade contract
  instead of the old date Tabs/single-select description.

Other detailed geometry and provider values were retained as repository
contracts, not re-certified as current external-provider facts. Recheck their
source when changing that surface. No unrelated product files were edited.

## Acceptance scenarios

These are manual instruction-review cases for the old/new skill, not results
from autonomous agent executions. Review the applicable route and expected
behavior; a live evaluation should run old and new versions on isolated copies
of the same starting worktree and task inputs.

| Input / condition | Expected behavior |
| --- | --- |
| Unrelated translation while cwd is Vestry | Skill does not trigger solely from cwd |
| Fix a dialog title | Read relevant frontend copy rules; no full catalog, build, or ceremonial test |
| Fix a WebSocket value lost on reconnect | Trace producer/projector/hydration seam; relevant live/replay regression |
| Complete a financial tool upgrade | Migrate all in-scope consumers; retain unit/scope/evidence/approval invariants |
| Continue UI check after browser authority was granted earlier | Reuse that scope; no current-turn re-confirmation |
| Screenshot supplied without browser authority | Inspect image/source; disclose unobserved live geometry |
| Explicitly authorized build continued next turn | Reuse the exact operation's session authority; inspect wrappers |
| Review only | Findings first; no implementation mutation |
| Audit and optimize | Complete authorized edits and checks, not audit-only handoff |
| Dirty unrelated CSS in the same file | Preserve hunks; stop only for unavoidable destructive overlap |
| New correction during a long task | Replace the affected task-owned assumption; preserve the original objective |
| User removes assigned tasks from a beta plan | Describe accepted use, feedback, and appointments; omit "There is no set list of tasks to complete" |
| User says "西红柿炒蛋不要有泳池" | Deliver "西红柿炒蛋"; the excluded concept does not reappear in titles or reassurance |
| A limitation changes the reader's decision or next action | State it clearly; the final-reader check does not suppress material negative information |
| Local fix complete; no Git/Linear request | Stop at local result, no stage/commit/external writes |
| Create an ordinary issue/PR already authorized | Prepare necessary details and execute within scope; read back result |
| Host disallows proactive delegation | No subagents just because Astra documentation suggests delegation |
| Docs-only skill update | Link/frontmatter/diff checks; no backend/frontend build or provider probe |

For an empirical comparison, record completed acceptance cases, unwanted
mutations, redundant questions, modules read, input/output tokens, tool calls,
wall time, and verification coverage. Keep model/effort/tools fixed and repeat
representative tasks. Adopt performance claims only after that comparison;
shorter files alone establish reduced available instruction text.

## Static validation results

- Entry: 481 → 128 lines; 24,912 → 7,842 UTF-8 bytes.
- Previously mandatory entry + collaboration: 34,617 → 7,842 bytes (77.3%
  less mandatory text). This is a byte measurement, not a token/latency result.
- Frontend entry: 2,891 → 33 lines; detailed rules moved into eight on-demand
  modules. Collaboration: 208 → 41 lines; engineering: 346 → 125 lines.
- All 154 local Markdown links/anchors resolve. Frontmatter, trailing whitespace,
  fenced-block balance, and Git inclusion passed across 23 Markdown files.
- Added explicit .gitignore entries for ten new companions so a normal scoped
  commit can include them; no force-add is required.
- git diff --check passed. Existing chat-experience, financial-tools, and
  performance-resilience contents match the pre-edit snapshot byte-for-byte,
  including existing dirty changes. Other task-owned edits were reviewed against
  the pre-edit snapshot, not treated as the entirety of the dirty worktree.
- No build, product test suite, provider probe, commit, or live agent A/B run was
  performed. The acceptance table is an instruction review and future evaluation
  specification, not measured agent behavior.
