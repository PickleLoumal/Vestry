# Factorial Design — Architecture × Information-Access Regime

Companion to [`../METHODOLOGY_v0_6.md`](../METHODOLOGY_v0_6.md). Defines the independent
variables, why the design is factorial rather than a single "architecture" factor, and the
fairness contract that makes the comparison construct-valid.

---

## 1. The root cause this design fixes

In v0.2–v0.5 the "architecture" treatment was confounded with **information completeness**.
The native arm received the gold facts; competitor arms had required fields deleted. So the
manipulation that varied between arms was *not* "which architecture" but "who was handed the
answer." Any apparent architecture effect was an information effect wearing an architecture
costume — a textbook confound (internal-validity failure).

The fix is to **promote information access to an explicit, manipulated factor** instead of
letting it leak silently per-arm. This is the central idea of the v0.6 design.

---

## 2. Factor A — Architecture (4 levels)

Each arm is a *transport + capability surface*, NOT a different information endowment. The
underlying ground-truth facts available in the world are identical; arms differ only in *how*
the model is allowed to reach them.

| Arm id | Description | Transport / capability |
|---|---|---|
| `vestry_native` | Typed ledger runtime | Typed read tools + typed operation schema with invariant enforcement |
| `spreadsheet_mcp` | Spreadsheet + MCP | Tabular cells exposed over a real MCP server (FastMCP), formula-style access |
| `connector_api` | Connector / Plaid-like | Normalized transactions over a real HTTP mock connector |
| `rag_transactions` | RAG over transactions | Retrieval over the transaction corpus with **real semantic embeddings (Voyage)** |

All four are **real local reference implementations** (see
[`baselines_realism.md`](baselines_realism.md)); none is a strawman text blob.

### 2.1 Hard fairness rules (per arm)
- **Same world facts.** Every arm has, *in principle reachable form*, the same underlying
  ledger facts. No arm is handed pre-extracted gold facts; no arm has required fields deleted.
- **No answer leakage.** Context builders may never read the gold end-state, the gold operation
  payloads, the target numbers, or the validator alias lists. (Enforced by code-review rule +
  Stage 2.5 check; see governance Appendix A.)
- **Symmetric effort budget.** Same max tool calls / retrieval depth ceiling across arms,
  recorded as a covariate, not silently tuned to favor one arm.
- **Same system/task prompt scaffold.** Only the architecture-specific transport section differs;
  the instruction, output schema, and safety rules are identical strings across arms.

---

## 3. Factor B — Information-Access Regime (2 levels)

This is the factor that was previously hidden. By manipulating it openly we can *measure* its
effect and separate it from architecture.

| Regime id | Definition | Purpose |
|---|---|---|
| `equal_access` | Every arm can reach **all** facts needed to solve the task through its own transport (no field is unreachable). | Isolates the *architecture* effect under information parity. This is the primary, fairest regime. |
| `differential_access` | A realistic, **symmetric** degradation: each arm experiences the information friction that is *intrinsic and authentic* to that architecture (e.g. RAG retrieval misses, connector category coarseness), applied by a documented, arm-agnostic rule — never by deleting only the competitors' fields. | Models real-world deployment friction; tests external validity. |

### 3.1 The critical distinction vs v0.5
- **v0.5 (wrong):** `facts.discard("manual_assets")` only for connector/spreadsheet arms — an
  asymmetric, hand-picked deletion that guaranteed competitor failure.
- **v0.6 (correct):** under `differential_access`, friction emerges from the *authentic
  mechanics* of each transport. RAG "misses" a fact only if the retriever genuinely fails to
  surface it from the same corpus; the connector "lacks" a field only if a real normalized
  connector schema genuinely lacks it. Friction is a property of the architecture under test,
  produced by the real implementation — not a per-arm cheat applied by the author.

If a fact cannot be reached by an arm under `differential_access`, that unreachability must be
(a) produced by the real reference implementation, and (b) documented in the datasheet as an
*architectural finding*, not engineered per task to manufacture a gap.

---

## 4. The 4 × 2 factorial

```
                 equal_access            differential_access
vestry_native      cell A1                    cell B1
spreadsheet_mcp    cell A2                    cell B2
connector_api      cell A3                    cell B3
rag_transactions   cell A4                    cell B4
```

Every task is run in **every cell** (fully crossed, within-task design), with k genuine repeats
(`temperature>0`) per cell. This yields a clean decomposition.

---

## 5. Hypotheses (pre-registered)

- **H1 (architecture main effect).** Under `equal_access`, `vestry_native` ASA > each
  competitor arm. *(This is the cleanest possible test of the moat claim: same model, same
  reachable facts, only the transport/typed-operation surface differs.)*
- **H2 (access main effect).** ASA is higher under `equal_access` than `differential_access`
  for all arms (sanity: information friction hurts).
- **H3 (interaction).** The architecture gap is **larger** under `differential_access` than
  `equal_access` if the native typed-operation surface confers robustness to information
  friction. Direction pre-registered; magnitude estimated.
- **H0-null (control).** On null/placebo tasks (designed so architecture is irrelevant), no arm
  differs. A violation invalidates the run (it would prove residual confound/leakage).
- **H-comp (competitor-should-win).** On tasks engineered to favor a competitor surface (e.g.
  bulk tabular reconciliation favoring spreadsheets), that competitor wins. Failure here signals
  a rigged harness.

Mapping of hypotheses to the statistical model is in
[`statistical_analysis_plan.md`](statistical_analysis_plan.md) §2 (the
`pass ~ architecture * access_regime + (1|task)` GLMM with planned contrasts).

---

## 6. Construct-validity guarantees produced by this design

1. **Architecture and information are no longer confounded** — information is a measured factor.
2. **No arm can be silently starved** — degradation must come from the real implementation under
   `differential_access`, symmetrically described.
3. **The native arm cannot be silently fed the answer** — answer-key reads are forbidden in all
   context builders and checked in Stage 2.5.
4. **Spurious gaps are detectable** — the null control would light up if any residual leakage
   remains.
5. **Over-rigging is detectable** — the competitor-should-win set would fail if the harness is
   tilted.

These five properties are the difference between "a benchmark that proves what its author wired
in" and "a benchmark whose result is informative regardless of who authored it."
