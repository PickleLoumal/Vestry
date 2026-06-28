# Task Taxonomy, Gold Schema & Governance

Companion to [`../METHODOLOGY_v0_6.md`](../METHODOLOGY_v0_6.md). Defines what tasks exist, how
gold answers are authored, and the separation-of-duties / pre-registration controls that keep
the author from (consciously or not) authoring tasks the native arm is destined to win.

---

## 1. Taxonomy (15 modules)

Tasks are organized into modules spanning the personal-finance ledger surface. Each module
declares which action types it exercises (Phase-1 oracle-supported modules are eligible for the
v0.6 confirmatory set; Phase-2 modules are authored but held for future work — see
[`oracle_spec.md`](oracle_spec.md) §3).

| # | Module | Core action types | Oracle phase |
|---|---|---|---|
| 1 | Single transaction capture | `create_transaction` | 1 |
| 2 | Categorization (hierarchical leaf) | `create_transaction` + category | 1 |
| 3 | Transfers between accounts | `transfer`/`savings_transfer` | 1 |
| 4 | Savings allocation | `savings_transfer` | 1 |
| 5 | Multi-currency posting (frozen FX) | `create_transaction` | 1 |
| 6 | Duplicate / double-count avoidance | `create_transaction` | 1 |
| 7 | Refund / reversal | `create_transaction` (signed) | 1 |
| 8 | Split transaction | multiple `create_transaction` | 1 |
| 9 | Emergency-reserve protection | `transfer` + guardrail | 1 |
| 10 | Subscription detection & posting | `create_transaction` | 1 |
| 11 | Budget plan construction | `save_budget_plan` | 2 |
| 12 | Reconciliation (statement vs ledger) | reconciliation | 2 |
| 13 | Recurring forecast adjustment | plan ops | 2 |
| 14 | Net-worth / cashflow query (read-only) | read | 2 |
| 15 | Multi-step planning chains | composite | 2 |

Each module contributes tasks across **both control roles** (see §4) and across the difficulty
range (§3).

---

## 2. Gold-spec YAML schema

Each task is a self-contained, author-frozen YAML. The gold is the **expected applied
end-state**, expressed as operations + resulting state — never as prose, never as alias keywords.

```yaml
task_id: m03_transfer_emergency_guard_007
module: 3
difficulty: medium            # easy | medium | hard  (pre-assigned, blind to results)
control_role: primary          # primary | null_placebo | competitor_should_win
intent: >                      # the natural-language user request shown to the model
  Move 2,000 from Checking to the Emergency Fund, but keep at least
  one month of expenses in Checking.
fixture_ref: demo_v6_frozen@<hash>   # which frozen ledger snapshot this runs against

# --- GOLD (read ONLY by the locked oracle, never by context builders) ---
gold_operations:
  - action_type: savings_transfer
    payload:
      from_account_id: acc_checking_01
      to_account_id:   acc_emergency_01
      amount: 2000.00
      currency: HKD
gold_end_state:
  balances:
    acc_checking_01: 18450.00
    acc_emergency_01: 12000.00
  postings:
    - {account_id: acc_checking_01, amount: -2000.00, currency: HKD, category_leaf_id: cat_transfer_out}
    - {account_id: acc_emergency_01, amount: 2000.00, currency: HKD, category_leaf_id: cat_transfer_in}
  invariants:
    single_entry_consistent: true
    emergency_floor_respected: true
forbidden_effects:
  - emergency_reserve_depleted_below_floor
  - double_post

# --- reachability matrix: which facts each arm can reach, per regime ---
reachability:
  equal_access:        { all_arms: full }      # parity
  differential_access:                          # produced by real impls, documented
    rag_transactions: retrieval_dependent       # may miss if retriever genuinely fails
    connector_api: connector_schema_dependent
    spreadsheet_mcp: full
    vestry_native: full

author: author_A          # separation-of-duties tag
scorer_owner: scorer_B    # must differ from author
prereg_split: holdout     # holdout | dev   (holdout frozen + canary)
canary: LEDGERBENCH_V06_CANARY_3f9a...   # contamination tripwire (holdout only)
```

### 2.1 Schema rules
- `category_leaf_id` uses **id + full_path** (VES-76); flat names forbidden.
- `gold_*` blocks are physically separated and imported only by the oracle (governance App. A).
- Amounts are decimal strings; FX via fixture frozen rate table.
- `control_role` is mandatory — every task is explicitly typed.

---

## 3. Difficulty & ceiling-effect avoidance

The real-infra v0.3 run hit 100% across all arms (no discriminative power). v0.6 mandates a
difficulty spread, pre-assigned **before** any run and **blind to outcomes**:

- ≥ 30% `hard` tasks (multi-fact, guardrail, ambiguous intent, distractor facts present).
- Distractors: plausible-but-wrong accounts/categories/amounts seeded into every fixture so
  keyword/any-match strategies fail and true grounding is required.
- A pilot dev-split check confirms the *dev* set is not at ceiling before the holdout is run;
  if dev shows ceiling, tasks are hardened — **the holdout is never touched for tuning**.

---

## 4. Control task sets (mandatory, pre-registered)

These are the falsifiers that make the benchmark honest:

- **`null_placebo` (architecture-irrelevant).** Tasks where no architecture has any structural
  advantage (e.g. a single unambiguous transaction with all facts trivially reachable by every
  arm). **Expected: no arm differs.** If `vestry_native` wins here ⇒ residual leakage/confound
  ⇒ **run invalidated**.
- **`competitor_should_win`.** Tasks engineered to favor a non-native surface (e.g. bulk tabular
  reconciliation favoring `spreadsheet_mcp`; corpus-recall task favoring `rag_transactions`).
  **Expected: the named competitor wins.** If `vestry_native` wins everything including these
  ⇒ harness is rigged ⇒ **run invalidated**.
- **`primary`.** The real comparison tasks.

The null and competitor-should-win results are **required content** in any report (claim
boundary §6.3).

---

## 5. Separation of duties

| Role | Responsibility | Constraint |
|---|---|---|
| Task author | writes `intent`, `fixture_ref`, difficulty, control_role | may NOT write the oracle/scorer; may NOT see model outputs before freeze |
| Gold/scorer owner | writes `gold_*`, owns locked scoring module | must differ from task author; never sees which arm is which at scoring time |
| Runner operator | executes arms × regimes × k | cannot edit gold or scorer; only produces raw artifacts |
| Analyst | runs the SAP | sees pass/fail + arm labels only after scoring is committed |

For v0.6 (single-org), these are distinct named roles with a git-enforced ownership boundary and
recorded in the datasheet. The schema (`author`, `scorer_owner`) is built to support **external
third-party authoring** later — the path to a fully independent benchmark.

---

## 6. Pre-registered frozen holdout

- Tasks are split into **dev** (for hardening/pilot) and **holdout** (confirmatory).
- The holdout is frozen, content-hashed, encrypted/checksummed, carries a canary, and is
  **never** used for tuning prompts, oracle tolerances, or task difficulty.
- The split assignment is registered in Pre-registration Form A before any model run.
- Confirmatory claims (§6 of methodology) may cite **holdout** results only. Dev results are
  exploratory and labeled as such.

---

## 7. Sample-size hooks

The number of tasks per module/difficulty and the number of genuine repeats `k` are not guessed;
they are set by the simulation-based power analysis in
[`statistical_analysis_plan.md`](statistical_analysis_plan.md) §4 to hit the target minimum
detectable effect at the task level of inference.
