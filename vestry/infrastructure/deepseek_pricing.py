"""Dated official USD tariffs. One source for recording and historical projections.

Sources checked 2026-10-11:
https://www.deepseek.com/platform/ (legacy V4 prices, locally verified 2026-07-25)
https://api-docs.deepseek.com/news/news260813/ (effective 2026-08-16 16:00Z)
https://api-docs.deepseek.com/news/news260821/ (Vision uses Flash tariff)
https://api-docs.deepseek.com/news/news260910/ (Flash price and Pro rerouting)
https://api-docs.deepseek.com/quick_start/pricing/ (UTC windows, weekends, holidays)
https://www.beijing.gov.cn/zhengce/zhengcefagui/202511/t20251104_4258873.html

July 25 is the start of verified legacy coverage, NOT an asserted price change.
Earlier records remain unpriced. Extend HOLIDAYS as official calendars are published.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal


@dataclass(frozen=True)
class DeepSeekTariff:
    start: str
    end: str | None
    models: tuple[str, ...]
    served_model: str
    off_peak: tuple[str, str, str]  # uncached input, cached input, output / 1M
    peak: tuple[str, str, str] | None = None

    @property
    def version(self) -> str:
        return f"deepseek-{self.served_model}-{self.start}"


V4_FLASH = "deepseek-v4-flash"
VISION = "deepseek-v4-flash-vision-exp"
PRO = "deepseek-v4-pro"
FLASH = "deepseek-flash"
TARIFFS = (
    DeepSeekTariff(
        "2026-07-25T00:00:00Z",
        "2026-08-16T16:00:00Z",
        (V4_FLASH,),
        "v4-flash",
        (".14", ".0028", ".28"),
    ),
    DeepSeekTariff(
        "2026-07-25T00:00:00Z",
        "2026-08-16T16:00:00Z",
        (PRO,),
        "v4-pro",
        (".435", ".003625", ".87"),
    ),
    DeepSeekTariff(
        "2026-08-16T16:00:00Z",
        "2026-09-10T04:00:00Z",
        (V4_FLASH,),
        "v4-flash",
        (".22", ".007", ".66"),
        (".44", ".014", "1.32"),
    ),
    DeepSeekTariff(
        "2026-08-21T00:00:00Z",
        "2026-09-10T04:00:00Z",
        (VISION,),
        "v4-flash",
        (".22", ".007", ".66"),
        (".44", ".014", "1.32"),
    ),
    DeepSeekTariff(
        "2026-08-16T16:00:00Z",
        "2026-09-14T04:00:00Z",
        (PRO,),
        "v4-pro",
        (".66", ".022", "1.98"),
        ("1.32", ".044", "3.96"),
    ),
    DeepSeekTariff(
        "2026-09-10T04:00:00Z",
        None,
        (FLASH, V4_FLASH, VISION),
        "v4.1-flash",
        (".15", ".003", ".60"),
        (".30", ".006", "1.20"),
    ),
    DeepSeekTariff(
        "2026-09-14T04:00:00Z",
        None,
        (PRO,),
        "v4.1-flash",
        (".15", ".003", ".60"),
        (".30", ".006", "1.20"),
    ),
)
# Official days off; adjusted working weekends are still off-peak.
HOLIDAYS = tuple(
    (date.fromisoformat(start), date.fromisoformat(end))
    for start, end in (
        ("2026-01-01", "2026-01-03"),
        ("2026-02-15", "2026-02-23"),
        ("2026-04-04", "2026-04-06"),
        ("2026-05-01", "2026-05-05"),
        ("2026-06-19", "2026-06-21"),
        ("2026-09-25", "2026-09-27"),
        ("2026-10-01", "2026-10-07"),
    )
)
PEAK_UTC_WINDOWS = ((1, 4), (6, 10))
EFFORT_SUFFIXES = ("none", "low", "high", "max")
MODELS = frozenset(model for tariff in TARIFFS for model in tariff.models)


def normalize_model(model: str) -> str:
    model = model.strip().lower()
    # Historical UI effort suffixes are not separate provider SKUs.
    for effort in EFFORT_SUFFIXES:
        suffix = f"-{effort}"
        if model.endswith(suffix) and model[: -len(suffix)] in MODELS:
            return model[: -len(suffix)]
    return model


def resolve_tariff(
    model: str, occurred_at: datetime
) -> tuple[DeepSeekTariff, tuple[Decimal, Decimal, Decimal]] | None:
    if occurred_at.tzinfo is None:
        raise ValueError("pricing requires a timezone-aware occurrence timestamp")
    at = occurred_at.astimezone(UTC)
    model = normalize_model(model)
    peak = (
        at.weekday() < 5
        and any(start <= at.hour < end for start, end in PEAK_UTC_WINDOWS)
        and not any(start <= at.date() <= end for start, end in HOLIDAYS)
    )
    for tariff in TARIFFS:
        if (
            model in tariff.models
            and datetime.fromisoformat(tariff.start) <= at
            and (tariff.end is None or at < datetime.fromisoformat(tariff.end))
        ):
            rates = tariff.peak if peak and tariff.peak else tariff.off_peak
            return tariff, tuple(Decimal(rate) for rate in rates)
    return None


def historical_cost_join_sql() -> str:
    """Generate a lateral projection from this same card, never rewrite receipts.

    Only constants owned by this module are interpolated. Actual provider costs
    always win. Unknown tariffs produce NULL rather than retaining stale guesses.
    """
    at = "COALESCE(usage.provider_occurred_at, usage.created_at)"
    utc = f"({at} AT TIME ZONE 'UTC')"
    holidays = " OR ".join(
        f"{utc}::date BETWEEN DATE '{start}' AND DATE '{end}'"
        for start, end in HOLIDAYS
    )
    windows = " OR ".join(
        f"EXTRACT(HOUR FROM {utc}) >= {start} AND EXTRACT(HOUR FROM {utc}) < {end}"
        for start, end in PEAK_UTC_WINDOWS
    )
    peak = f"(EXTRACT(ISODOW FROM {utc}) < 6 AND ({windows}) AND NOT ({holidays}))"
    aliases = ", ".join(f"card.model || '-{effort}'" for effort in EFFORT_SUFFIXES)
    rows = []
    for tariff in TARIFFS:
        for model in tariff.models:
            rates = (*tariff.off_peak, *(tariff.peak or tariff.off_peak))
            rows.append(
                "("
                + ",".join(
                    (
                        f"'{model}'",
                        f"'{tariff.start}'::timestamptz",
                        f"'{tariff.end or 'infinity'}'::timestamptz",
                        f"'{tariff.version}'",
                        *rates,
                    )
                )
                + ")"
            )
    values = ",\n".join(rows)
    cost = (
        "ROUND(10000 * (GREATEST(usage.input_tokens - "
        "LEAST(usage.cached_input_tokens, usage.input_tokens), 0) * rate.input + "
        "LEAST(usage.cached_input_tokens, usage.input_tokens) * rate.cached + "
        "usage.output_tokens * rate.output))::bigint"
    )
    return f"""
    LEFT JOIN LATERAL (
      SELECT card.version,
        CASE WHEN {peak} THEN card.pi ELSE card.i END AS input,
        CASE WHEN {peak} THEN card.pc ELSE card.c END AS cached,
        CASE WHEN {peak} THEN card.po ELSE card.o END AS output
      FROM (VALUES {values}) AS card(model, starts, ends, version, i, c, o, pi, pc, po)
      WHERE lower(usage.provider) = 'deepseek'
        AND (lower(usage.model) = card.model OR lower(usage.model) IN
          ({aliases}))
        AND {at} >= card.starts AND {at} < card.ends
    ) AS rate ON TRUE
    CROSS JOIN LATERAL (
      SELECT CASE WHEN usage.cost_source = 'actual' THEN usage.cost_usd_ticks
        WHEN lower(usage.provider) = 'deepseek' AND lower(usage.model) NOT IN
          ('deepseek-web-search', 'deepseek-web-fetch') THEN {cost}
        WHEN usage.cost_source = 'estimated' THEN usage.cost_usd_ticks
        ELSE NULL END AS ticks,
        CASE WHEN usage.cost_source = 'actual' THEN
          CASE WHEN usage.cost_usd_ticks IS NOT NULL THEN 'actual' END
        WHEN lower(usage.provider) = 'deepseek' AND lower(usage.model) NOT IN
          ('deepseek-web-search', 'deepseek-web-fetch') THEN
          CASE WHEN rate.version IS NOT NULL THEN 'estimated' END
        WHEN usage.cost_usd_ticks IS NOT NULL THEN usage.cost_source END AS source,
        rate.version AS pricing_version
    ) AS effective_cost
    """
