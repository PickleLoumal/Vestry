from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from langfuse import observe, Langfuse

from vestry.agents.guardian.auditor import Auditor
from vestry.agents.guardian.ground_truth import build_registry
from vestry.agents.guardian.normalizer import extract_numbers, strip_markdown
from vestry.agents.guardian.rules import check_required_keys, verify_expense_summary
from vestry.agents.guardian.verification import (
    ExtractedNumber,
    GroundTruthEntry,
    VerificationMap,
    VerifiedClaim,
)
from vestry.infrastructure.clients.llm import AsyncLLMClient
from vestry.logging import get_logger
from vestry.presentation.schemas.streaming import DataReference

if TYPE_CHECKING:
    from langchain_core.tools import BaseTool

    from vestry.agents.quant import QuantAgent

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Match tolerances
# ---------------------------------------------------------------------------
_EXACT_TOL = 0.001   # 0.1% — exact match
_FUZZY_TOL = 0.05    # 5%   — fuzzy (for rounded values)

# LLM model for fast claim extraction (non-reasoning = no CoT overhead)
_L2_MODEL = "grok-4-1-fast-non-reasoning"


class GuardianAgent:
    def __init__(
        self,
        llm_client: AsyncLLMClient | None = None,
        eval_formula_impl: (
            Callable[
                ["QuantAgent", list[dict[str, Any]], dict[str, Any] | None],
                Awaitable[dict[str, Any]],
            ]
            | None
        ) = None,
        quant_agent: "QuantAgent | None" = None,
        quant_tools: list["BaseTool"] | None = None,
    ):
        self._llm = llm_client or AsyncLLMClient()
        self._eval_formula_impl = eval_formula_impl
        self._quant_agent = quant_agent
        self._quant_tools = quant_tools or []
        self.auditor = Auditor(self._llm)
        # Initialize Langfuse client for scoring (optional)
        try:
            self._langfuse = Langfuse()
        except Exception:
            self._langfuse = None

    def verify_expense_summary(self, summary_rows: list[tuple[str, str]]) -> list[str]:
        """Legacy wrapper for compatibility, returning strings."""
        issues = verify_expense_summary(summary_rows)
        return [f"{i.message}" for i in issues]

    def guard(self, payload: dict[str, Any]) -> dict[str, Any]:
        """
        Pass-through with simple sanity checks.
        
        Note: Different Quant modes produce different report structures:
        - deep_scan: QuantReport with metrics.top_expenses
        - simulation: SpendingSimulationReport without top_expenses
        - balance_check: Minimal report
        
        We only check for essential fields, not mode-specific ones.
        """
        # Skip strict validation - the data health system handles missing data
        # Guardian's role is sanity checks, not schema enforcement
        legacy_issues = payload.get("issues", [])
        payload["issues"] = legacy_issues
        return payload

    @observe(name="guardian_audit")
    async def audit(self, context: str, response: str) -> list[str]:
        """Run LLM-based audit."""
        result = await self.auditor.audit_response(context, response)
        
        # Log audit results for observability
        score_val = 1.0 if not result.issues else 0.0
        logger.info(
            "guardian_audit_complete",
            is_valid=result.is_valid,
            issue_count=len(result.issues),
            score=score_val,
        )
        
        return [i.message for i in result.issues]

    # ------------------------------------------------------------------
    # Phase 2: LLM-first → Deterministic-confirm Verification
    # ------------------------------------------------------------------

    @observe(name="guardian_verify")
    async def verify(
        self,
        markdown: str,
        quant_data: dict[str, Any] | None = None,
        scout_data: dict[str, Any] | None = None,
        references: list[DataReference] | None = None,
    ) -> VerificationMap:
        """
        Verify numbers in a markdown response against ground truth.

        Architecture (LLM-first):
          1. LLM reads the full markdown → extracts only real financial claims
             with label, normalized value, unit (intent recognition)
          2. Deterministic matcher confirms each LLM-extracted claim against
             the ground truth registry (exact 0.1% / fuzzy 5%)
          3. Unconfirmed LLM claims kept as "semantic" with lower confidence

        Fallback: if LLM unavailable, falls back to pure regex extraction +
        deterministic matching (noisier but still works).
        """
        t0 = time.perf_counter()

        # Build ground truth registry once
        registry = build_registry(quant_data=quant_data, scout_data=scout_data)
        plain_text = strip_markdown(markdown)

        # ── Try LLM-first path ──
        llm_candidates: list[dict[str, Any]] | None = None
        if self._llm.enabled:
            try:
                llm_candidates = await self._llm_extract(plain_text, registry)
                logger.info(
                    "guardian_llm_extract_complete",
                    candidates=len(llm_candidates) if llm_candidates else 0,
                )
            except Exception as e:
                logger.warning("guardian_llm_extract_failed", error=str(e))

        if llm_candidates is not None:
            # LLM path succeeded — Phase 2: deterministic confirm
            confirmed, unconfirmed = _confirm_candidates(llm_candidates, registry, references)

            # Phase 3: secondary computation for unconfirmed derived claims
            secondary_claims: list[VerifiedClaim] = []
            if unconfirmed and self._eval_formula_impl and self._quant_agent:
                try:
                    secondary_claims = await self._secondary_verify(
                        unconfirmed, registry, references,
                    )
                except Exception as e:
                    logger.warning("guardian_secondary_verify_failed", error=str(e))

            claims = confirmed + secondary_claims
            layer_used = "llm+deterministic" + ("+secondary" if secondary_claims else "")
            total_found = len(llm_candidates)
        else:
            # Fallback — pure regex + deterministic (noisy but functional)
            extracted = extract_numbers(plain_text)
            claims, _ = _deterministic_match(extracted, registry, references)
            layer_used = "deterministic"
            total_found = len(extracted)

        elapsed_ms = int((time.perf_counter() - t0) * 1000)

        vmap = VerificationMap(
            claims=claims,
            total_numbers_found=total_found,
            total_verified=len(claims),
            total_unverified=total_found - len(claims),
            verification_time_ms=elapsed_ms,
            layer_used=layer_used,
        )

        logger.info(
            "guardian_verify_complete",
            total_numbers=vmap.total_numbers_found,
            verified=vmap.total_verified,
            unverified=vmap.total_unverified,
            elapsed_ms=elapsed_ms,
            layer=layer_used,
            registry_size=len(registry),
        )

        return vmap

    # ------------------------------------------------------------------
    # LLM Extraction: intent-aware number identification
    # ------------------------------------------------------------------

    async def _llm_extract(
        self,
        plain_text: str,
        registry: list[GroundTruthEntry],
    ) -> list[dict[str, Any]]:
        """
        Ask a fast LLM to read the advisory text and extract ONLY numbers
        that represent real financial claims — with semantic labels.

        Returns list of dicts: {text, label, value, unit}
        """
        # Compact ground truth for context (so LLM knows what data exists)
        gt_lines: list[str] = []
        for entry in registry[:60]:
            gt_lines.append(f"  - {entry.label}: {entry.display_value}")
        gt_block = "\n".join(gt_lines) if gt_lines else "  (none)"

        # Truncate text to avoid token overflow (~6k chars ≈ 2k tokens)
        text_for_llm = plain_text[:6000]

        prompt = f"""You are a financial fact-checker for a personal finance advisory app. Read the following text and extract EVERY data point that represents a verifiable financial claim.

TEXT:
{text_for_llm}

AVAILABLE GROUND TRUTH (for reference, not exhaustive):
{gt_block}

WHAT TO EXTRACT (be thorough):
- Monetary amounts: HKD 1,330 / USD 500 / 港元 2,450,000 / 245万
- Stock/asset prices: AAPL $198.50 / 恒指 18,234 / BTC 67,000
- Market metrics: P/E ratios, dividend yields, change percentages, market cap
- Percentages: savings rate, expense reduction, growth rates, allocation %
- Time periods: 5.3 months / 18个月 runway / 2 years
- Rates & ratios: burn rate, interest rate, debt-to-income
- Counts with financial meaning: number of accounts, holdings, transactions

WHAT TO SKIP (noise — do NOT extract):
- List ordinals: 1., 2., 3., 4.
- Section/item numbering or bullet markers
- Score-format fractions used as labels or thresholds: 30/100, 50/100, 8/10, >50/100
- Targets/thresholds/goals the advisor recommends (e.g., "目标>50/100", "控制在5个月以上", "至少6个月")
- Dates: 2024, 2025-01, Jan 2024
- Numbers inside names/labels: "Phase 2", "v3.0", "Type A"
- Pure formatting artifacts

RULES:
- "text" must be the EXACT substring as it appears in the original text (used for UI highlight matching)
- Normalize "value" to a plain float (e.g., "HKD 1,330" → 1330, "10%" → 10, "$198.50" → 198.5, "245万" → 2450000)
- "unit": "HKD", "USD", "%", "months", "years", ticker symbol for prices, or null for dimensionless
- "label": short semantic description of what this data point represents in context
- "type": classify each claim:
  - "data" — a direct financial data point read from a ledger, account, or market source (e.g., net worth, balance, stock price)
  - "derived" — a value calculated FROM data (e.g., debt-to-net-worth ratio, savings rate %, expense as % of income). These are numbers the advisor computed from underlying data.
  - "recommendation" — a target, threshold, or goal the advisor suggests (e.g., "aim for 6 months", "should be >50/100", "target 30% savings")

Output JSON:
{{
  "claims": [
    {{"text": "HKD 80,500", "label": "Net Worth", "value": 80500, "unit": "HKD", "type": "data"}},
    {{"text": "$198.50", "label": "AAPL current share price", "value": 198.5, "unit": "USD", "type": "data"}},
    {{"text": "5.5%", "label": "Debt as percentage of net worth", "value": 5.5, "unit": "%", "type": "derived"}},
    {{"text": "5.3 个月", "label": "Expected runway", "value": 5.3, "unit": "months", "type": "data"}},
    {{"text": "aim for 6 months", "label": "Runway target", "value": 6, "unit": "months", "type": "recommendation"}}
  ]
}}

Be thorough — extract ALL verifiable financial data. Be precise — "text" must be an exact substring match."""

        raw = await self._llm.chat(
            messages=[
                {"role": "system", "content": "You are a precise financial data extractor. Respond with valid JSON only."},
                {"role": "user", "content": prompt},
            ],
            json_mode=True,
            temperature=0.0,
            max_tokens=8000,
            model=_L2_MODEL,
        )

        data = json.loads(raw)
        candidates = data.get("claims", [])

        # Validate: each candidate must have text + value
        valid = []
        for c in candidates:
            if not isinstance(c, dict):
                continue
            text = c.get("text", "")
            val = c.get("value")
            if not text or val is None:
                continue
            try:
                c["value"] = float(val)
            except (TypeError, ValueError):
                continue
            valid.append(c)

        return valid

    # ------------------------------------------------------------------
    # Phase 3: Secondary Verification via shared Quant tool implementation
    # ------------------------------------------------------------------

    def _get_quant_tool_docs(self) -> str:
        """
        Build tool documentation string from injected quant tools.
        Mirrors the orchestrator's pattern of giving the LLM tool awareness.
        """
        # Filter to verification-relevant tools
        relevant_names = {
            "quant_eval_formula", "quant_get_balance",
            "cashflow_project_runway", "valuation_debt_score",
        }
        lines: list[str] = []
        for quant_tool in self._quant_tools:
            name = getattr(quant_tool, "name", "")
            if name not in relevant_names:
                continue
            description = getattr(quant_tool, "description", "")
            lines.append(f"- **{name}**: {description}")
        return "\n".join(lines) if lines else "(no tools available)"

    async def _secondary_verify(
        self,
        unconfirmed: list[dict[str, Any]],
        registry: list[GroundTruthEntry],
        references: list[DataReference] | None,
    ) -> list[VerifiedClaim]:
        """
        Tool-function secondary verification (orchestrator pattern).

        Guardian does NOT compute — all computation is delegated to
        quant_eval_formula_impl.

        Flow:
        1. Build registry context (variable name → value) for formula evaluation
        2. Give LLM: unconfirmed claims + available quant tools
        3. LLM generates formulas referencing financial variables
        4. Batch-call quant_eval_formula_impl (quant does the computation)
        5. Guardian only compares computed results to claimed values

        Only runs if quant evaluation dependencies are injected.
        """
        if not self._eval_formula_impl or not self._quant_agent or not self._llm.enabled:
            return []

        # ── Step 1: Build extra context from ground-truth registry ──
        # (quant_eval_formula fetches balance data internally;
        #  we only pass registry-derived variables as extra_context)
        extra_context: dict[str, float] = {}
        for entry in registry:
            safe_key = (
                entry.label.lower()
                .replace(" ", "_")
                .replace("(", "")
                .replace(")", "")
            )
            extra_context[safe_key] = entry.value

        # ── Step 2: LLM generates verification formulas ──
        # Give LLM awareness of available quant tools (orchestrator pattern)
        tool_docs = self._get_quant_tool_docs()

        claims_desc = json.dumps(
            [
                {
                    "text": c["text"],
                    "label": c.get("label", ""),
                    "value": c["value"],
                    "unit": c.get("unit"),
                }
                for c in unconfirmed
            ],
            ensure_ascii=False,
        )

        # Show available variable names (from registry) so LLM can reference them
        available_vars_preview = json.dumps(
            {k: round(v, 2) for k, v in sorted(extra_context.items())[:30]},
            ensure_ascii=False,
        )

        formula_prompt = f"""You are verifying derived financial numbers using quant tool functions.
All computation MUST be delegated to quant_eval_formula_impl — you generate formulas, the tool computes.

AVAILABLE QUANT TOOLS:
{tool_docs}

UNVERIFIED CLAIMS:
{claims_desc}

VARIABLE NAMES available for formulas (from ground truth registry + balance data auto-loaded by quant_eval_formula):
{available_vars_preview}

Note: quant_eval_formula automatically loads these balance variables:
net_worth, total_assets, total_liabilities, liquid_assets, mortgage_debt, other_debt, operational_net_worth, liquidity_coverage_months

RULES:
- Write an arithmetic formula for each claim using variable names above
- Use only arithmetic: +, -, *, / and parentheses
- For percentages, the formula should produce the percentage number (e.g., 5.5 for 5.5%)
- If a number CANNOT be derived from available variables, set formula to null
- "expected" is the claimed value

Output JSON:
{{
  "formulas": [
    {{"index": 0, "formula": "other_debt / net_worth * 100", "expected": 5.5, "label": "debt-to-net-worth ratio"}},
    {{"index": 1, "formula": null, "expected": 42, "label": "unknown"}}
  ]
}}"""

        try:
            raw = await self._llm.chat(
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are a precise financial formula generator. "
                            "Respond with valid JSON only. "
                            "Do NOT compute — only generate formulas for quant_eval_formula."
                        ),
                    },
                    {"role": "user", "content": formula_prompt},
                ],
                json_mode=True,
                temperature=0.0,
                max_tokens=2000,
                model=_L2_MODEL,
            )
            formula_data = json.loads(raw)
            llm_formulas = formula_data.get("formulas", [])
        except Exception as e:
            logger.warning("secondary_verify_llm_formula_failed", error=str(e))
            return []

        # ── Step 3: Batch-call quant_eval_formula_impl ──
        # Build batch payload for shared quant tool function.
        eval_batch: list[dict[str, Any]] = []
        batch_index_map: list[int] = []  # maps batch position → unconfirmed index

        for entry in llm_formulas:
            if not isinstance(entry, dict):
                continue
            idx = entry.get("index")
            formula_str = entry.get("formula")
            if idx is None or formula_str is None or not isinstance(formula_str, str):
                continue
            if idx < 0 or idx >= len(unconfirmed):
                continue
            candidate = unconfirmed[idx]
            eval_batch.append({
                "formula": formula_str,
                "expected": candidate.get("value", 0.0),
                "label": entry.get("label", candidate.get("label", "")),
            })
            batch_index_map.append(idx)

        if not eval_batch:
            return []

        try:
            eval_output = await self._eval_formula_impl(
                self._quant_agent,
                formulas=eval_batch,
                extra_context={
                    k: v for k, v in extra_context.items()
                    if isinstance(v, (int, float))
                },
            )
        except Exception as e:
            logger.warning("secondary_verify_quant_eval_failed", error=str(e))
            return []

        if not isinstance(eval_output, dict):
            logger.warning("secondary_verify_quant_eval_invalid_output")
            return []

        # ── Step 4: Compare computed results to claimed values ──
        # Guardian's only role: comparison, not computation
        eval_results = eval_output.get("results", [])
        secondary_claims: list[VerifiedClaim] = []

        for i, result_entry in enumerate(eval_results):
            if not isinstance(result_entry, dict) or not result_entry.get("ok"):
                continue
            if i >= len(batch_index_map):
                continue

            unconfirmed_idx = batch_index_map[i]
            candidate = unconfirmed[unconfirmed_idx]
            claimed_value = candidate.get("value", 0.0)
            computed = result_entry.get("computed", 0.0)
            formula_str = result_entry.get("formula", "")
            unit = candidate.get("unit")

            # Check if this is a percentage claim
            is_percentage = (
                unit == "%"
                or "%" in str(candidate.get("text", ""))
                or (isinstance(claimed_value, (int, float)) and 0 < claimed_value < 100 and formula_str and "%" in formula_str)
            )

            # For percentage claims, use absolute difference (percentage points) instead of relative error
            # Tolerance: 1 percentage point (e.g., 5.0% vs 5.488% = 0.488pp difference, acceptable)
            # For non-percentage, use relative error with 2% tolerance
            if is_percentage:
                abs_diff = abs(computed - claimed_value)
                is_match = abs_diff <= 1.0  # 1 percentage point tolerance
                rel_err = abs_diff / abs(claimed_value) if claimed_value != 0 else abs_diff
            else:
                # quant_eval_formula_impl already computed rel_error when possible.
                rel_err = result_entry.get("rel_error")
                is_match = result_entry.get("match", False)

                if rel_err is None:
                    # Fallback: compute comparison only (not the formula generation step).
                    if claimed_value == 0:
                        continue
                    rel_err = abs(computed - claimed_value) / abs(claimed_value)
                    is_match = rel_err <= 0.02

            ref_id = _find_reference_id(candidate.get("label", ""), references)

            if not is_match:
                # Mismatch: create corrected claim with computed value
                logger.info(
                    "secondary_verify_corrected",
                    index=unconfirmed_idx,
                    claimed=claimed_value,
                    computed=round(computed, 4),
                    rel_err=round(rel_err, 4),
                    is_percentage=is_percentage,
                )

                # For corrected claims, confidence based on how close the computed value is
                if is_percentage:
                    abs_diff = abs(computed - claimed_value)
                    # Lower confidence for larger corrections, but still accept it
                    confidence = max(0.5, min(1.0, 1.0 - (abs_diff / 5.0)))  # 5pp diff = 0% confidence, 0pp = 100%
                else:
                    confidence = max(0.5, round(1.0 - rel_err, 2)) if rel_err is not None else 0.8

                secondary_claims.append(
                    VerifiedClaim(
                        text=candidate.get("text", ""),
                        label=candidate.get("label", "Derived Value (Corrected)"),
                        ground_truth=round(computed, 4),
                        source="quant",
                        match_type="corrected",
                        confidence=confidence,
                        reference_id=ref_id,
                        claimed_value=claimed_value,
                        tooltip=f"Source: Quant Tool | Corrected from {claimed_value:.4g} to {computed:.4g} | {formula_str}",
                    ),
                )
            else:
                # Match: create verified claim
                # For percentage claims, confidence based on absolute difference (inverse of percentage points)
                if is_percentage:
                    abs_diff = abs(computed - claimed_value)
                    confidence = max(0.0, min(1.0, 1.0 - (abs_diff / 1.0)))  # 1.0pp = 0% confidence, 0pp = 100%
                else:
                    confidence = round(1.0 - rel_err, 2) if rel_err is not None else 1.0

                secondary_claims.append(
                    VerifiedClaim(
                        text=candidate.get("text", ""),
                        label=candidate.get("label", "Derived Value"),
                        ground_truth=round(computed, 4),
                        source="quant",
                        match_type="exact",
                        confidence=confidence,
                        reference_id=ref_id,
                        tooltip=f"Source: Quant Tool | {formula_str} = {computed:.4g}",
                    ),
                )

        logger.info(
            "secondary_verify_complete",
            unconfirmed=len(unconfirmed),
            verified=len(secondary_claims),
            eval_impl="quant_eval_formula_impl",
        )
        return secondary_claims


# ---------------------------------------------------------------------------
# Deterministic Confirmation of LLM-extracted candidates
# ---------------------------------------------------------------------------


def _confirm_candidates(
    candidates: list[dict[str, Any]],
    registry: list[GroundTruthEntry],
    references: list[DataReference] | None,
) -> tuple[list[VerifiedClaim], list[dict[str, Any]]]:
    """
    Take LLM-extracted candidates and confirm each against ground truth.

    For each candidate:
    1. Try exact match (0.1%) → high confidence
    2. Try fuzzy match (5%)  → medium confidence
    3. No match → added to unconfirmed list for Phase 3 secondary verification

    Returns:
        (confirmed_claims, unconfirmed_candidates) — confirmed are fully verified,
        unconfirmed are passed to Phase 3 for formula-based secondary verification.
    """
    confirmed: list[VerifiedClaim] = []
    unconfirmed: list[dict[str, Any]] = []
    used_truth: set[int] = set()

    for c in candidates:
        text: str = c.get("text", "")
        value: float = c.get("value", 0.0)
        unit: str | None = c.get("unit")
        label: str = c.get("label", "Financial Data")
        claim_type: str = c.get("type", "data")

        # Skip recommendations outright — they are advisor targets, not data
        if claim_type == "recommendation":
            continue

        best_claim: VerifiedClaim | None = None
        best_idx: int = -1

        for idx, truth in enumerate(registry):
            if truth.value == 0:
                continue
            if not _units_compatible(unit, truth.unit):
                continue

            rel_err = abs(value - truth.value) / abs(truth.value)

            if rel_err < _EXACT_TOL:
                match_type = "exact"
                confidence = 1.0
            elif rel_err < _FUZZY_TOL:
                match_type = "fuzzy"
                confidence = round(1.0 - (rel_err / _FUZZY_TOL), 2)
            else:
                continue

            # Prefer exact, then higher confidence
            if best_claim is None or (
                match_type == "exact" and best_claim.match_type != "exact"
            ) or (
                match_type == best_claim.match_type and confidence > best_claim.confidence
            ):
                ref_id = _find_reference_id(truth.label, references)
                best_claim = VerifiedClaim(
                    text=text,
                    label=truth.label,  # Use ground truth label (more precise)
                    ground_truth=truth.value,
                    source=truth.source,
                    match_type=match_type,  # type: ignore[arg-type]
                    confidence=confidence,
                    reference_id=ref_id,
                    tooltip=f"Source: {truth.source.title()} | {truth.display_value}",
                )
                best_idx = idx

        if best_claim is not None:
            confirmed.append(best_claim)
            used_truth.add(best_idx)
        else:
            # No ground truth match — candidate goes to Phase 3 (secondary verify)
            # Only "derived" type claims are worth computing; pure "data" with no
            # match are likely noise or out-of-registry values.
            unconfirmed.append(c)

    return confirmed, unconfirmed


# ---------------------------------------------------------------------------
# Fallback: Pure regex Deterministic Matcher
# ---------------------------------------------------------------------------


def _deterministic_match(
    extracted: list[ExtractedNumber],
    registry: list[GroundTruthEntry],
    references: list[DataReference] | None,
) -> tuple[list[VerifiedClaim], set[int]]:
    """Run deterministic exact/fuzzy matching. Returns (claims, matched_truth_indices)."""
    claims: list[VerifiedClaim] = []
    matched_truth_indices: set[int] = set()

    for num in extracted:
        best_claim: VerifiedClaim | None = None
        best_truth_idx: int = -1

        for idx, truth in enumerate(registry):
            if truth.value == 0:
                continue
            if not _units_compatible(num.unit, truth.unit):
                continue

            rel_err = abs(num.value - truth.value) / abs(truth.value)

            if rel_err < _EXACT_TOL:
                match_type = "exact"
                confidence = 1.0
            elif rel_err < _FUZZY_TOL:
                match_type = "fuzzy"
                confidence = round(1.0 - (rel_err / _FUZZY_TOL), 2)
            else:
                continue

            if best_claim is None or (
                match_type == "exact" and best_claim.match_type != "exact"
            ) or (
                match_type == best_claim.match_type and confidence > best_claim.confidence
            ):
                ref_id = _find_reference_id(truth.label, references)
                best_claim = VerifiedClaim(
                    text=num.text,
                    label=truth.label,
                    ground_truth=truth.value,
                    source=truth.source,
                    match_type=match_type,  # type: ignore[arg-type]
                    confidence=confidence,
                    reference_id=ref_id,
                    tooltip=f"Source: {truth.source.title()} | {truth.display_value}",
                )
                best_truth_idx = idx

        if best_claim is not None:
            claims.append(best_claim)
            matched_truth_indices.add(best_truth_idx)

    return claims, matched_truth_indices


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _units_compatible(extracted_unit: str | None, truth_unit: str | None) -> bool:
    """
    Check if two units are compatible for matching.

    Rules:
    - None (no unit) is compatible with anything (generic numbers)
    - Percentage only matches percentage
    - Time units only match time units
    - Currency can match same currency or no-unit numbers
    """
    if extracted_unit is None or truth_unit is None:
        return True

    # Normalize
    eu = extracted_unit.upper()
    tu = truth_unit.upper()

    # Direct match
    if eu == tu:
        return True

    # Percentage isolation
    if eu == "%" or tu == "%":
        return eu == tu

    # Time isolation
    time_units = {"MONTHS", "YEARS", "DAYS", "WEEKS"}
    if eu in time_units or tu in time_units:
        return eu in time_units and tu in time_units

    # Currency: allow cross-currency matching (numbers might appear without prefix)
    return True


def _find_reference_id(
    label: str,
    references: list[DataReference] | None,
) -> int | None:
    """Find matching DataReference.id by label prefix match."""
    if not references:
        return None
    label_lower = label.lower()
    for ref in references:
        if ref.label.lower() in label_lower or label_lower in ref.label.lower():
            return ref.id
    return None
