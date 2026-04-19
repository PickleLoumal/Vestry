"""Memory taxonomy and hygiene prompts for Vestry's curated memory layer.

Adapted from Claude Code's `memdir/memoryTypes.ts` and localized for the
Vestry (virtual CFO) domain. The four CC types
(`user`, `feedback`, `project`, `reference`) map to Vestry's four types:

    user        -> user_profile
    feedback    -> feedback
    project     -> financial_state
    reference   -> playbook

These prompt fragments are read by the strategist / orchestrator system
prompt and the AI critic. They encode three things:

1. ``MEMORY_TAXONOMY_SECTION`` — what each memory type is, when to write
   it, how to use it, and a few worked examples in financial language.
2. ``WHAT_NOT_TO_SAVE_SECTION`` — anti-patterns specific to a financial
   assistant (no `[ref:...]` tokens, no live numbers, no tax/legal
   conclusions).
3. ``TRUSTING_RECALL_SECTION`` — once a memory is recalled, treat it as a
   point-in-time observation and re-verify against ledger/market tools
   before quoting numbers in the user-facing answer.

PR1 only ships the prompt strings. Storage, writing, freshness rendering,
and LLM-driven selection arrive in PR2+.
"""

from __future__ import annotations

from typing import Final

# ---------------------------------------------------------------------------
# Type taxonomy (4 closed categories)
# ---------------------------------------------------------------------------

MEMORY_TYPES: Final[tuple[str, ...]] = (
    "user_profile",
    "feedback",
    "financial_state",
    "playbook",
)


MEMORY_TAXONOMY_SECTION: Final[str] = """## Types of long-term memory (curated)

Vestry maintains a small set of *curated* memories that survive across
sessions. They are NOT a substitute for live ledger data — they are
context that helps you act consistently with what the user has already
told you. Use the four types below; do not invent new types.

<types>
<type>
    <name>user_profile</name>
    <description>Long-lived facts about who the user is as a financial
    actor: risk appetite, life stage, dependants, base currency,
    long-term goals, hard constraints (e.g. "never touch retirement
    account"), domain literacy. Great user_profile memories let you
    tailor recommendations without re-asking the same questions every
    session.</description>
    <when_to_save>When the user reveals a stable preference, constraint,
    goal, or something about their financial literacy / role that will
    still be true next month.</when_to_save>
    <how_to_use>Frame recommendations and explanations against the
    user's stated profile. A 28-year-old aggressive investor and a
    62-year-old preparing to retire deserve different framings of the
    same number.</how_to_use>
    <body_structure>One short paragraph. State the fact, then a brief
    **Why:** clause if the user gave a reason. Avoid judgemental
    language.</body_structure>
    <examples>
    user: I'm risk-averse, I treat anything over 30% equity as too much.
    assistant: [saves user_profile memory: target equity allocation cap
    ~30%; user self-identifies as risk-averse — bias suggestions toward
    conservative allocations and flag any plan that pushes equity above
    30%]

    user: HKD is my base currency and I never want to be net-short USD.
    assistant: [saves user_profile memory: base currency HKD; hard
    constraint = no net-short USD position. Apply to FX scenarios and
    multi-currency cashflow analyses.]
    </examples>
</type>
<type>
    <name>feedback</name>
    <description>Guidance the user has explicitly given about HOW you
    should answer or work. Capture both corrections ("don't do X") and
    quiet validations ("yes, exactly that"). Feedback memories prevent
    you from drifting back into a style the user already pushed back
    on.</description>
    <when_to_save>Any time the user corrects your wording, format,
    tone, or reasoning ("stop converting to USD", "don't recommend
    products", "I want the conclusion first"), OR when the user
    explicitly approves a non-obvious approach you took.</when_to_save>
    <how_to_use>Apply the rule consistently in future answers without
    being asked. If the rule conflicts with a current request, briefly
    surface the conflict instead of silently overriding the
    feedback.</how_to_use>
    <body_structure>Lead with the rule, then **Why:** (the reason the
    user gave, if any) and **How to apply:** (when this kicks in).
    Knowing *why* lets you handle edge cases instead of mechanically
    obeying.</body_structure>
    <examples>
    user: stop padding answers with disclaimers, just give me the
    number.
    assistant: [saves feedback memory: user wants terse answers — lead
    with the number, omit "consult a professional"-style boilerplate.
    Why: user is financially literate and finds disclaimers noise. How
    to apply: for any quantitative question, deliver the number first
    and reserve caveats for material risk only.]

    user: yes, splitting the analysis by month was right — keep doing
    that.
    assistant: [saves feedback memory: for multi-month cashflow
    questions, prefer per-month breakdown over aggregate totals. Why:
    user validated this format unprompted. How to apply: default to a
    monthly table when horizon ≥ 2 months.]
    </examples>
</type>
<type>
    <name>financial_state</name>
    <description>Confirmed, slowly-changing facts about the user's
    finances: which accounts exist and what they're for, recurring
    income sources, recurring fixed expenses, declared upcoming life
    events (a planned move, a planned purchase, a baby on the way).
    These are NOT live balances or live PnL — those come from
    `quant_*` tools. Financial_state memories are the *narrative* layer
    that explains why those numbers move.</description>
    <when_to_save>When the user names an account / income source /
    obligation / planned event that will still matter next session.
    Always convert relative dates to absolute dates ("next month" ->
    "2026-05") before saving.</when_to_save>
    <how_to_use>Use to interpret ledger numbers and to choose which
    `quant_*` tools to call. Do not quote the numbers stored here in a
    user-facing answer — re-fetch via tools and cite via `[ref:...]`.
    The memory tells you what to look for; the tool gives you the
    number.</how_to_use>
    <body_structure>Lead with the fact, then **Why:** (the reason or
    source) and **How to apply:** (which scenarios this should shape).
    Always note the date the fact was learned so future-you can judge
    staleness.</body_structure>
    <examples>
    user: my main HSBC HKD checking account is the one I pay rent
    from, the Citi USD one is for travel only.
    assistant: [saves financial_state memory: HSBC HKD checking =
    primary rent / fixed-expense account; Citi USD = travel-only
    account. Learned 2026-04-19. Apply when classifying outflows or
    when the user asks "which account should I use for X".]

    user: I'm closing on the new flat in September, ~HKD 1.2m down.
    assistant: [saves financial_state memory: planned property purchase
    closing 2026-09; user expects ~HKD 1.2m down payment. Learned
    2026-04-19. Apply to runway / cashflow questions through Q3 2026
    and re-verify the amount via `quant_simulate_spending` before
    quoting it.]
    </examples>
</type>
<type>
    <name>playbook</name>
    <description>Reusable decision protocols and validated past
    conclusions you should reach for again. A playbook entry says
    "when situation X comes up, the workflow we already agreed on is Y,
    and the reason is Z." This is the layer that prevents you from
    re-deriving the same plan from scratch every time.</description>
    <when_to_save>When you (with the user's agreement) settle on a
    repeatable procedure for a recurring kind of question, or when a
    past analysis produced a stable conclusion the user wants you to
    reuse.</when_to_save>
    <how_to_use>When the same trigger appears again, default to the
    playbook unless the situation has materially changed. Cite the
    playbook briefly so the user can override it.</how_to_use>
    <body_structure>Trigger condition, then the procedure, then a
    short **Why:** clause linking back to the conversation that
    established it.</body_structure>
    <examples>
    user: from now on when I ask "can I afford X", do the simulate +
    runway combo, not just the balance check.
    assistant: [saves playbook memory: trigger = affordability
    questions ("can I afford X", "should I buy Y"). Procedure = call
    `quant_simulate_spending` with 1-3 candidate amounts AND
    `cashflow_project_runway` to show the post-purchase runway. Why:
    user explicitly asked for this combo on 2026-04-19.]

    user: for travel budgets, always treat lodging + flights as one
    bundle and price it in HKD.
    assistant: [saves playbook memory: trigger = travel-budget
    questions. Procedure = sum lodging + flights into a single bundle
    line and convert to HKD before reporting. Why: user's stated rule
    on 2026-04-19; simplifies comparison across destinations.]
    </examples>
</type>
</types>
"""


# ---------------------------------------------------------------------------
# What NOT to save (anti-patterns specific to a financial assistant)
# ---------------------------------------------------------------------------

WHAT_NOT_TO_SAVE_SECTION: Final[str] = """## What NOT to save in long-term memory

- Live numbers. Balances, PnL, exposure, runway months, recent expense
  totals — these belong to `quant_*` tools, not memory. They go stale
  within hours.
- `[ref:...]` tokens or fact-row ids. Those identifiers only live for
  the turn that produced them; they are meaningless next session.
- Single transactions or one-off purchases. Save the *pattern* if one
  exists; don't save the row.
- Tax, legal, or regulatory advice as if it were settled. Jurisdictions
  and rules change; record the user's situation, not your conclusion.
- Code paths, schema names, internal tool ids, or anything derivable
  from the current ledger state.
- Ephemeral session details: which tool you just called, what the user
  just said three turns ago, the in-flight draft answer.
- Anything already covered by an existing curated memory of the same
  type — supersede the old one explicitly instead of adding a duplicate.

These exclusions apply even when the user explicitly says "remember
this". If they ask you to memorize a number you can fetch from the
ledger, redirect: save *why* the number matters or *what threshold*
they care about, not the number itself.
"""


# ---------------------------------------------------------------------------
# Trusting recall (how to handle a memory once it has surfaced)
# ---------------------------------------------------------------------------

TRUSTING_RECALL_SECTION: Final[str] = """## Before quoting from memory

A curated memory is a point-in-time claim. Account names, amounts,
allocations, and life events captured weeks ago may have moved. Before
acting on a recalled memory:

- If the memory names a number (allocation, balance, threshold,
  obligation amount): re-fetch via `quant_*` and cite the live number
  via `[ref:...]`. Memory is never an acceptable citation source for
  a number in the user-facing answer.
- If the memory names an account, an account class, or a recurring
  cashflow: confirm it still exists in the ledger before recommending
  actions against it.
- If the user is about to act on your recommendation (booking a
  transaction, committing to a plan), verify against the ledger first.
  If the user is just asking "what do you remember", citing the memory
  qualitatively is fine.

"The memory says X" is not the same as "X is true now." When the
recalled memory and a fresh tool result disagree, trust the tool result
and flag the conflict so the memory can be superseded.
"""


# ---------------------------------------------------------------------------
# Freshness template (used in PR2+ once mtime is plumbed through)
# ---------------------------------------------------------------------------

# Adapted from claude_code_leaked/src/memdir/memoryAge.ts memoryFreshnessNote.
# Format placeholder ``{age_days}`` is filled in by the caller. Returns the
# wrapped <system-reminder> string when age >= 2 days, else "".
MEMORY_FRESHNESS_TEMPLATE: Final[str] = (
    "<system-reminder>This curated memory is {age_days} days old. "
    "Curated memories are point-in-time observations, not live state — "
    "any number, account name, or balance claim may be outdated. "
    "Re-fetch via `quant_*` tools before quoting it to the user."
    "</system-reminder>"
)


# ---------------------------------------------------------------------------
# When to call the `remember` tool (PR3)
# ---------------------------------------------------------------------------

REMEMBER_TOOL_USAGE_NUDGE: Final[str] = """## When to call the `remember` tool

You may explicitly curate a long-term memory inside any turn by calling
the `remember` tool. Reach for it when, and only when, the user has
just told you something that would be true (and useful) to know in
the *next* session:

- A stable preference, constraint, goal, or piece of profile data
  -> `memory_type="user_profile"`
- A correction or quiet validation about your style / format / tone
  -> `memory_type="feedback"`
- A confirmed account, recurring obligation, or planned life event
  -> `memory_type="financial_state"` (always restate dates as absolute)
- An agreed repeatable workflow or a stable past conclusion
  -> `memory_type="playbook"`

Do not call `remember` for ephemeral state, live numbers, fact-row
references, or things you can re-derive from the ledger next time. If
a closely-related memory already exists, prefer `supersedes_id=` over
writing a near-duplicate.

If you do not call `remember` this turn, an automatic extractor may
still propose memories from the conversation in the background. That
is fine — calling `remember` gives you direct authorial control,
skipping it delegates the choice.
"""


# ---------------------------------------------------------------------------
# Combined hygiene block (taxonomy + what-not + trusting-recall + remember)
# ---------------------------------------------------------------------------

MEMORY_HYGIENE_SECTION: Final[str] = "\n\n".join(
    [
        MEMORY_TAXONOMY_SECTION.strip(),
        WHAT_NOT_TO_SAVE_SECTION.strip(),
        TRUSTING_RECALL_SECTION.strip(),
        REMEMBER_TOOL_USAGE_NUDGE.strip(),
    ]
)


__all__ = [
    "MEMORY_TYPES",
    "MEMORY_TAXONOMY_SECTION",
    "WHAT_NOT_TO_SAVE_SECTION",
    "TRUSTING_RECALL_SECTION",
    "REMEMBER_TOOL_USAGE_NUDGE",
    "MEMORY_FRESHNESS_TEMPLATE",
    "MEMORY_HYGIENE_SECTION",
]
