"""Evidence layer for Dream's spending/lifestyle profile synthesis.

The signal layer is intentionally deterministic: transaction/session writes
only record auditable observations. Dream can later batch those observations
into narrative ``user_profile`` memory rows.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal
from uuid import UUID

import asyncpg

from vestry.logging import get_logger

if TYPE_CHECKING:
    from vestry.infrastructure.rag.memory import MemoryService

logger = get_logger(__name__)

SourceKind = Literal["transaction", "session"]

_HYPOTHETICAL_MARKERS = (
    "如果",
    "假设",
    "可能",
    "会不会",
    "要不要",
    "should i",
    "what if",
    "maybe",
)
_EXPLICIT_SELF_MARKERS = (
    "我通常",
    "我经常",
    "我常常",
    "我喜欢",
    "我偏好",
    "我习惯",
    "我基本上",
    "我一直",
    "i usually",
    "i often",
    "i like",
    "i prefer",
    "my usual",
)
_BREAKFAST_MARKERS = ("早餐", "早饭", "breakfast", "morning")
_DINING_MARKERS = (
    "餐",
    "饭",
    "早餐",
    "午餐",
    "晚餐",
    "外食",
    "dining",
    "restaurant",
    "breakfast",
    "lunch",
    "dinner",
    "cafe",
    "coffee",
    "food",
    "takeout",
    "takeaway",
)
_GROCERY_MARKERS = (
    "买菜",
    "菜市场",
    "超市",
    "grocery",
    "groceries",
    "supermarket",
    "wellcome",
    "parknshop",
    "marketplace",
)
_UBER_MARKERS = ("uber", "优步")
_TRAVEL_MARKERS = (
    "机票",
    "航班",
    "航空",
    "机场",
    "flight",
    "airline",
    "airfare",
    "ticket",
    "cathay",
    "airasia",
    "hk express",
)
_MCDONALDS_MARKERS = ("麦当劳", "mcdonald", "mcdonalds", "mcd")


@dataclass(frozen=True, slots=True)
class ProfileSignalInput:
    """A deterministic observation ready to be persisted as evidence."""

    user_id: str
    signal_key: str
    signal_type: str
    source_kind: SourceKind
    source_id: str
    observed_at: datetime
    label: str
    metadata: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.7


@dataclass(frozen=True, slots=True)
class ProfileSignal(ProfileSignalInput):
    """Persisted profile signal row."""

    id: UUID | None = None
    consolidated_at: datetime | None = None
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ProfileClaimCandidate:
    """Thresholded evidence bundle that Dream may turn into prose."""

    signal_key: str
    signal_type: str
    label: str
    wording: str
    evidence_ids: tuple[str, ...]
    evidence_count: int
    source_scope: str
    confidence: float
    metadata: dict[str, Any] = field(default_factory=dict)


def _contains_any(text: str, markers: Iterable[str]) -> bool:
    return any(marker in text for marker in markers)


def _normalize_text(*parts: object) -> str:
    return " ".join(str(part or "") for part in parts).strip().lower()


def _observed_at(value: date | datetime | None) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime.combine(value, time.min, tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _money_metadata(
    *,
    amount: Decimal | str | float | int | None,
    currency: str | None,
) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    if amount is not None:
        meta["amount"] = str(amount)
    if currency:
        meta["currency"] = currency
    return meta


def _make_signal(
    *,
    user_id: str,
    signal_key: str,
    signal_type: str,
    source_kind: SourceKind,
    source_id: str,
    observed_at: datetime,
    label: str,
    metadata: dict[str, Any] | None = None,
    confidence: float = 0.7,
) -> ProfileSignalInput:
    return ProfileSignalInput(
        user_id=user_id,
        signal_key=signal_key,
        signal_type=signal_type,
        source_kind=source_kind,
        source_id=source_id,
        observed_at=observed_at,
        label=label,
        metadata=metadata or {},
        confidence=max(0.0, min(1.0, confidence)),
    )


def extract_transaction_profile_signals(
    *,
    user_id: str,
    transaction_id: str,
    description: str,
    transaction_type: str,
    transaction_date: date | datetime | None,
    category_label: str | None = None,
    tags: list[str] | None = None,
    amount: Decimal | str | float | int | None = None,
    currency: str | None = None,
) -> list[ProfileSignalInput]:
    """Extract deterministic lifestyle signals from one persisted transaction."""

    if (transaction_type or "").lower() not in {"expense", "investment"}:
        return []

    tag_text = " ".join(tags or [])
    text = _normalize_text(description, category_label, tag_text)
    observed = _observed_at(transaction_date)
    base_meta = {
        "description": description,
        "category_label": category_label,
        "tags": tags or [],
        **_money_metadata(amount=amount, currency=currency),
    }
    signals: list[ProfileSignalInput] = []

    is_mcdonalds = _contains_any(text, _MCDONALDS_MARKERS)
    if is_mcdonalds:
        signals.append(
            _make_signal(
                user_id=user_id,
                signal_key="merchant:mcdonalds",
                signal_type="merchant_preference",
                source_kind="transaction",
                source_id=transaction_id,
                observed_at=observed,
                label="麦当劳消费",
                metadata={**base_meta, "merchant": "mcdonalds"},
                confidence=0.76,
            )
        )
        if _contains_any(text, _BREAKFAST_MARKERS):
            signals.append(
                _make_signal(
                    user_id=user_id,
                    signal_key="meal:breakfast:mcdonalds",
                    signal_type="preference",
                    source_kind="transaction",
                    source_id=transaction_id,
                    observed_at=observed,
                    label="早餐麦当劳",
                    metadata={
                        **base_meta,
                        "merchant": "mcdonalds",
                        "meal": "breakfast",
                    },
                    confidence=0.78,
                )
            )

    if _contains_any(text, _UBER_MARKERS):
        signals.append(
            _make_signal(
                user_id=user_id,
                signal_key="transport:uber",
                signal_type="transport_preference",
                source_kind="transaction",
                source_id=transaction_id,
                observed_at=observed,
                label="Uber 出行",
                metadata={**base_meta, "mode": "uber"},
                confidence=0.78,
            )
        )

    if _contains_any(text, _TRAVEL_MARKERS):
        signals.append(
            _make_signal(
                user_id=user_id,
                signal_key="travel:flights",
                signal_type="lifestyle_interest",
                source_kind="transaction",
                source_id=transaction_id,
                observed_at=observed,
                label="机票/航班旅行",
                metadata={**base_meta, "travel_signal": "flight"},
                confidence=0.72,
            )
        )

    if _contains_any(text, _GROCERY_MARKERS):
        signals.append(
            _make_signal(
                user_id=user_id,
                signal_key="category:grocery",
                signal_type="category_pattern",
                source_kind="transaction",
                source_id=transaction_id,
                observed_at=observed,
                label="买菜/超市",
                metadata=base_meta,
                confidence=0.7,
            )
        )
    elif is_mcdonalds or _contains_any(text, _DINING_MARKERS):
        signals.append(
            _make_signal(
                user_id=user_id,
                signal_key="category:dining_out",
                signal_type="category_pattern",
                source_kind="transaction",
                source_id=transaction_id,
                observed_at=observed,
                label="外食/餐饮",
                metadata=base_meta,
                confidence=0.68,
            )
        )

    return _dedupe_signal_inputs(signals)


def extract_session_profile_signals(
    *,
    user_id: str,
    session_id: str,
    interaction_id: str,
    query: str,
    created_at: datetime | None = None,
) -> list[ProfileSignalInput]:
    """Extract profile signals from explicit user self-disclosure only."""

    text = _normalize_text(query)
    if not text or _contains_any(text, _HYPOTHETICAL_MARKERS):
        return []
    if not _contains_any(text, _EXPLICIT_SELF_MARKERS):
        return []

    observed = _observed_at(created_at)
    source_id = f"{session_id}:{interaction_id}"
    base_meta = {
        "session_id": session_id,
        "interaction_id": interaction_id,
        "query": query,
    }
    signals: list[ProfileSignalInput] = []

    if _contains_any(text, _MCDONALDS_MARKERS):
        signals.append(
            _make_signal(
                user_id=user_id,
                signal_key="merchant:mcdonalds",
                signal_type="merchant_preference",
                source_kind="session",
                source_id=source_id,
                observed_at=observed,
                label="麦当劳偏好",
                metadata={**base_meta, "merchant": "mcdonalds"},
                confidence=0.82,
            )
        )
        if _contains_any(text, _BREAKFAST_MARKERS):
            signals.append(
                _make_signal(
                    user_id=user_id,
                    signal_key="meal:breakfast:mcdonalds",
                    signal_type="preference",
                    source_kind="session",
                    source_id=source_id,
                    observed_at=observed,
                    label="早餐麦当劳",
                    metadata={
                        **base_meta,
                        "merchant": "mcdonalds",
                        "meal": "breakfast",
                    },
                    confidence=0.84,
                )
            )

    if _contains_any(text, ("外食", "不做饭", "eat out", "takeout", "takeaway")):
        signals.append(
            _make_signal(
                user_id=user_id,
                signal_key="category:dining_out",
                signal_type="category_pattern",
                source_kind="session",
                source_id=source_id,
                observed_at=observed,
                label="外食倾向",
                metadata=base_meta,
                confidence=0.8,
            )
        )

    if _contains_any(text, _UBER_MARKERS):
        signals.append(
            _make_signal(
                user_id=user_id,
                signal_key="transport:uber",
                signal_type="transport_preference",
                source_kind="session",
                source_id=source_id,
                observed_at=observed,
                label="Uber 出行",
                metadata={**base_meta, "mode": "uber"},
                confidence=0.83,
            )
        )

    if _contains_any(text, ("旅行", "旅游", "travel", "trip")):
        signals.append(
            _make_signal(
                user_id=user_id,
                signal_key="travel:general",
                signal_type="lifestyle_interest",
                source_kind="session",
                source_id=source_id,
                observed_at=observed,
                label="旅行兴趣",
                metadata=base_meta,
                confidence=0.8,
            )
        )

    return _dedupe_signal_inputs(signals)


def _dedupe_signal_inputs(
    signals: list[ProfileSignalInput],
) -> list[ProfileSignalInput]:
    seen: set[tuple[str, str, str]] = set()
    deduped: list[ProfileSignalInput] = []
    for signal in signals:
        key = (signal.signal_key, signal.source_kind, signal.source_id)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(signal)
    return deduped


def build_profile_claim_candidates(
    signals: Iterable[ProfileSignalInput | ProfileSignal],
    *,
    min_positive_evidence: int = 3,
) -> list[ProfileClaimCandidate]:
    """Group raw evidence into conservative profile-claim candidates."""

    grouped: dict[str, list[ProfileSignalInput | ProfileSignal]] = defaultdict(list)
    for signal in signals:
        grouped[signal.signal_key].append(signal)

    candidates: list[ProfileClaimCandidate] = []
    for signal_key, group in grouped.items():
        unique = _unique_by_source(group)
        if len(unique) < min_positive_evidence:
            continue
        sample = unique[0]
        evidence_ids = tuple(_evidence_id(signal) for signal in unique)
        source_scope = _source_scope(unique)
        avg_conf = sum(signal.confidence for signal in unique) / len(unique)
        candidates.append(
            ProfileClaimCandidate(
                signal_key=signal_key,
                signal_type=sample.signal_type,
                label=sample.label,
                wording=_wording_for_signal(signal_key, sample.label),
                evidence_ids=evidence_ids,
                evidence_count=len(unique),
                source_scope=source_scope,
                confidence=round(min(0.95, avg_conf + 0.05), 2),
                metadata=_candidate_metadata(unique),
            )
        )

    dining = _unique_by_source(grouped.get("category:dining_out", []))
    grocery = _unique_by_source(grouped.get("category:grocery", []))
    total_food = len(dining) + len(grocery)
    grocery_cap = max(1, int(total_food * 0.15))
    if len(dining) >= 4 and total_food >= 4 and len(grocery) <= grocery_cap:
        candidates.append(
            ProfileClaimCandidate(
                signal_key="pattern:dining_over_grocery",
                signal_type="lifestyle_pattern",
                label="外食倾向",
                wording="最近餐饮记录更偏外食, 买菜/超市类证据相对少。",
                evidence_ids=tuple(_evidence_id(signal) for signal in dining[:8]),
                evidence_count=len(dining),
                source_scope=_source_scope(dining),
                confidence=0.74,
                metadata={"dining_count": len(dining), "grocery_count": len(grocery)},
            )
        )

    candidates.sort(key=lambda item: (-item.confidence, item.signal_key))
    return candidates


def _unique_by_source(
    signals: Iterable[ProfileSignalInput | ProfileSignal],
) -> list[ProfileSignalInput | ProfileSignal]:
    seen: set[tuple[str, str]] = set()
    out: list[ProfileSignalInput | ProfileSignal] = []
    for signal in signals:
        key = (signal.source_kind, signal.source_id)
        if key in seen:
            continue
        seen.add(key)
        out.append(signal)
    return out


def _evidence_id(signal: ProfileSignalInput | ProfileSignal) -> str:
    if isinstance(signal, ProfileSignal) and signal.id is not None:
        return str(signal.id)
    return f"{signal.source_kind}:{signal.source_id}:{signal.signal_key}"


def _source_scope(signals: Iterable[ProfileSignalInput | ProfileSignal]) -> str:
    kinds = {signal.source_kind for signal in signals}
    if kinds == {"transaction"}:
        return "transaction"
    if kinds == {"session"}:
        return "session"
    return "mixed"


def _candidate_metadata(
    signals: list[ProfileSignalInput | ProfileSignal],
) -> dict[str, Any]:
    source_counts = Counter(signal.source_kind for signal in signals)
    return {
        "source_counts": dict(source_counts),
        "latest_observed_at": max(signal.observed_at for signal in signals).isoformat(),
    }


def _wording_for_signal(signal_key: str, label: str) -> str:
    if signal_key == "meal:breakfast:mcdonalds":
        return "早餐场景多次出现麦当劳, 可谨慎视为最近的早餐偏好。"
    if signal_key == "merchant:mcdonalds":
        return "麦当劳多次出现在记录中, 是最近值得记住的消费偏好。"
    if signal_key == "transport:uber":
        return "出行记录多次出现 Uber, 最近出行方式可能偏向 Uber。"
    if signal_key in {"travel:flights", "travel:general"}:
        return "近期多次出现旅行相关记录, 旅行是用户生活画像的一部分。"
    if signal_key == "category:dining_out":
        return "近期多次出现外食/餐饮记录, 可作为生活习惯线索。"
    return f"{label} 多次出现, 可作为低风险生活偏好线索。"


class ProfileSignalService:
    """Storage service for auditable Dream profile evidence."""

    def __init__(self, *, memory_service: MemoryService) -> None:
        self._memory = memory_service

    async def record_transaction_signal(
        self,
        *,
        user_id: str,
        transaction_id: str,
        description: str,
        transaction_type: str,
        transaction_date: date | datetime | None,
        category_label: str | None = None,
        tags: list[str] | None = None,
        amount: Decimal | str | float | int | None = None,
        currency: str | None = None,
        conn: asyncpg.Connection | None = None,
    ) -> list[ProfileSignal]:
        signals = extract_transaction_profile_signals(
            user_id=user_id,
            transaction_id=transaction_id,
            description=description,
            transaction_type=transaction_type,
            transaction_date=transaction_date,
            category_label=category_label,
            tags=tags,
            amount=amount,
            currency=currency,
        )
        persisted = await self.record_signals(signals, conn=conn)
        return persisted

    async def record_session_signal(
        self,
        *,
        user_id: str,
        session_id: str,
        interaction_id: str,
        query: str,
        created_at: datetime | None = None,
        conn: asyncpg.Connection | None = None,
    ) -> list[ProfileSignal]:
        signals = extract_session_profile_signals(
            user_id=user_id,
            session_id=session_id,
            interaction_id=interaction_id,
            query=query,
            created_at=created_at,
        )
        return await self.record_signals(signals, conn=conn)

    async def record_signals(
        self,
        signals: Iterable[ProfileSignalInput],
        *,
        conn: asyncpg.Connection | None = None,
    ) -> list[ProfileSignal]:
        prepared = list(signals)
        if not prepared:
            return []
        if conn is not None:
            return [await self._insert_signal(conn, signal) for signal in prepared]
        async with self._memory._connection() as fresh:
            return [await self._insert_signal(fresh, signal) for signal in prepared]

    async def list_candidates_for_dream(
        self,
        *,
        user_id: str,
        limit: int = 500,
    ) -> list[ProfileClaimCandidate]:
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT id, user_id, signal_key, signal_type, source_kind,
                       source_id, observed_at, label, metadata, confidence,
                       consolidated_at, created_at
                FROM rag_profile_signals
                WHERE user_id = $1 AND consolidated_at IS NULL
                ORDER BY observed_at DESC, created_at DESC
                LIMIT $2
                """,
                user_id,
                limit,
            )
        return build_profile_claim_candidates([self._row_to_model(row) for row in rows])

    async def list_unconsolidated_signals(
        self,
        *,
        user_id: str,
        limit: int = 500,
    ) -> list[ProfileSignal]:
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT id, user_id, signal_key, signal_type, source_kind,
                       source_id, observed_at, label, metadata, confidence,
                       consolidated_at, created_at
                FROM rag_profile_signals
                WHERE user_id = $1 AND consolidated_at IS NULL
                ORDER BY observed_at DESC, created_at DESC
                LIMIT $2
                """,
                user_id,
                limit,
            )
        return [self._row_to_model(row) for row in rows]

    async def list_by_ids(
        self,
        *,
        user_id: str,
        ids: Iterable[str | UUID],
    ) -> list[ProfileSignal]:
        signal_ids: list[UUID] = []
        seen: set[UUID] = set()
        for raw in ids:
            try:
                signal_id = raw if isinstance(raw, UUID) else UUID(str(raw))
            except (TypeError, ValueError):
                continue
            if signal_id in seen:
                continue
            seen.add(signal_id)
            signal_ids.append(signal_id)
        if not signal_ids:
            return []
        async with self._memory._connection() as conn:
            rows = await conn.fetch(
                """
                SELECT id, user_id, signal_key, signal_type, source_kind,
                       source_id, observed_at, label, metadata, confidence,
                       consolidated_at, created_at
                FROM rag_profile_signals
                WHERE user_id = $1 AND id = ANY($2::uuid[])
                ORDER BY observed_at DESC, created_at DESC
                """,
                user_id,
                signal_ids,
            )
        return [self._row_to_model(row) for row in rows]

    async def mark_consolidated(
        self,
        evidence_ids: Iterable[str | UUID] | None = None,
        *,
        user_id: str,
        conn: asyncpg.Connection | None = None,
    ) -> int:
        user_key = user_id.strip()
        if not user_key:
            return 0
        ids: list[UUID] = []
        for raw in evidence_ids or ():
            try:
                ids.append(raw if isinstance(raw, UUID) else UUID(str(raw)))
            except (TypeError, ValueError):
                continue
        if not ids:
            return 0
        if conn is not None:
            return await self._mark_consolidated(conn, user_id=user_key, ids=ids)
        async with self._memory._connection() as fresh:
            return await self._mark_consolidated(fresh, user_id=user_key, ids=ids)

    async def delete_source_signals(
        self,
        *,
        user_id: str,
        source_kind: SourceKind,
        source_id: str,
        conn: asyncpg.Connection | None = None,
    ) -> int:
        if conn is not None:
            return await self._delete_source_signals(
                conn,
                user_id=user_id,
                source_kind=source_kind,
                source_id=source_id,
            )
        async with self._memory._connection() as fresh:
            return await self._delete_source_signals(
                fresh,
                user_id=user_id,
                source_kind=source_kind,
                source_id=source_id,
            )

    async def _insert_signal(
        self,
        conn: asyncpg.Connection,
        signal: ProfileSignalInput,
    ) -> ProfileSignal:
        row = await conn.fetchrow(
            """
            INSERT INTO rag_profile_signals (
                user_id, signal_key, signal_type, source_kind, source_id,
                observed_at, label, metadata, confidence
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8::jsonb, $9)
            ON CONFLICT (user_id, signal_key, source_kind, source_id)
            DO UPDATE SET
                observed_at = EXCLUDED.observed_at,
                label = EXCLUDED.label,
                metadata = EXCLUDED.metadata,
                confidence = GREATEST(
                    rag_profile_signals.confidence,
                    EXCLUDED.confidence
                )
            RETURNING id, user_id, signal_key, signal_type, source_kind,
                      source_id, observed_at, label, metadata, confidence,
                      consolidated_at, created_at
            """,
            signal.user_id,
            signal.signal_key,
            signal.signal_type,
            signal.source_kind,
            signal.source_id,
            signal.observed_at,
            signal.label,
            json.dumps(signal.metadata),
            signal.confidence,
        )
        return self._row_to_model(row)

    @staticmethod
    async def _mark_consolidated(
        conn: asyncpg.Connection,
        *,
        user_id: str,
        ids: list[UUID],
    ) -> int:
        result = await conn.execute(
            """
            UPDATE rag_profile_signals
            SET consolidated_at = NOW()
            WHERE id = ANY($1::uuid[])
              AND user_id = $2
              AND consolidated_at IS NULL
            """,
            ids,
            user_id,
        )
        match = re.search(r"\d+", result)
        return int(match.group(0)) if match else 0

    @staticmethod
    async def _delete_source_signals(
        conn: asyncpg.Connection,
        *,
        user_id: str,
        source_kind: SourceKind,
        source_id: str,
    ) -> int:
        result = await conn.execute(
            """
            DELETE FROM rag_profile_signals
            WHERE user_id = $1 AND source_kind = $2 AND source_id = $3
            """,
            user_id,
            source_kind,
            source_id,
        )
        match = re.search(r"\d+", result)
        return int(match.group(0)) if match else 0

    @staticmethod
    def _row_to_model(row: asyncpg.Record) -> ProfileSignal:
        metadata = row["metadata"] or {}
        if isinstance(metadata, str):
            try:
                metadata = json.loads(metadata)
            except json.JSONDecodeError:
                metadata = {}
        return ProfileSignal(
            id=row["id"],
            user_id=row["user_id"],
            signal_key=row["signal_key"],
            signal_type=row["signal_type"],
            source_kind=row["source_kind"],
            source_id=row["source_id"],
            observed_at=row["observed_at"],
            label=row["label"],
            metadata=dict(metadata) if isinstance(metadata, dict) else {},
            confidence=float(row["confidence"]),
            consolidated_at=row["consolidated_at"],
            created_at=row["created_at"],
        )


def render_profile_signal_inventory(candidates: Iterable[ProfileClaimCandidate]) -> str:
    lines: list[str] = []
    for candidate in candidates:
        evidence = ", ".join(candidate.evidence_ids[:8])
        lines.append(
            "- "
            f"key={candidate.signal_key} type={candidate.signal_type} "
            f"confidence={candidate.confidence:.2f} "
            f"evidence_count={candidate.evidence_count} "
            f"source_scope={candidate.source_scope}\n"
            f"  label: {candidate.label}\n"
            f"  wording: {candidate.wording}\n"
            f"  evidence_ids: {evidence}"
        )
    return "\n".join(lines)


__all__ = [
    "ProfileClaimCandidate",
    "ProfileSignal",
    "ProfileSignalInput",
    "ProfileSignalService",
    "build_profile_claim_candidates",
    "extract_session_profile_signals",
    "extract_transaction_profile_signals",
    "render_profile_signal_inventory",
]
