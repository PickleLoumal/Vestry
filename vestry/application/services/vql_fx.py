"""Native ledger FX observations for typed currency calculations."""

from decimal import Decimal

from pydantic import BaseModel, Field
from pydantic_core import to_jsonable_python

from vestry.attribution.financial_evidence import format_currency
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.ledger.repositories.fx import LedgerFxService
from vestry.temporal_types import Timestamp
from vestry.vql.catalog import Relation
from vestry.vql.native_plan import NativeSource
from vestry.vql.parameters import RecordedObservation


class FxObservation(BaseModel):
    id: str
    base_currency: str
    quote_currency: str
    rate: Decimal = Field(
        gt=0,
        json_schema_extra={
            "unit": "currency",
            "currency_field": "quote_currency",
            "per_unit_field": "base_currency",
            "measure": "fx_rate",
        },
    )
    observed_at: Timestamp
    source: str


def fx_observations(payload):
    return [
        EvidenceObservation(
            source="ledger",
            kind="price",
            label=f"FX {row['base_currency']}/{row['quote_currency']}",
            numeric_value=Decimal(row["rate"]),
            display_value=format_currency(
                row["rate"],
                row["quote_currency"],
                per_unit=row["base_currency"],
                measure="fx_rate",
            ),
            unit=row["quote_currency"],
            currency=row["quote_currency"],
            per_unit=row["base_currency"],
            measure="fx_rate",
            temporal_scope=row["observed_at"],
            locator=f"rates.{index}.rate",
            metadata={"provider": row["source"], "rate_as_of": row["observed_at"]},
        )
        for index, row in enumerate(payload["rates"])
    ]


def fx_relation(provider, columns):
    async def read(args):
        service = LedgerFxService(market_data_provider=provider)
        statement, context = await service.rate_observation_relation(
            as_of=args.as_of, known_at=args.known_at
        )
        scope = {
            **context,
            "as_of": args.as_of.isoformat(),
            "known_at": args.known_at.isoformat() if args.known_at else None,
            "rate_policy": "latest_stored_within_7_days_on_or_before_as_of",
        }
        return NativeSource(
            statement,
            ("base_currency", "quote_currency"),
            lambda rows: {
                **context,
                "rates": to_jsonable_python(rows),
                "query_scope": scope,
            },
            scope=scope,
            unique_keys=(("base_currency", "quote_currency"),),
        )

    return Relation(
        domain="financial",
        view="fx",
        producer="ledger.fx",
        execution="relation",
        temporal_basis="latest_stored_rate_at_observation_date",
        parameters=RecordedObservation,
        execute=read,
        extractors=(fx_observations,),
        rows="rates",
        keys=("base_currency", "quote_currency"),
        columns=columns(FxObservation),
        default_columns=(
            "base_currency",
            "quote_currency",
            "rate",
            "observed_at",
            "source",
        ),
        meaning=(
            "Canonical dated ledger FX snapshot: latest stored observation per pair "
            "within seven days on or before as_of. known_at restricts "
            "observations to ledger publications through that instant. The frozen "
            "pre-upgrade observations retain their original recorded dates. "
            "Rate is quote currency per one base currency; multiply a base amount "
            "by its bound rate to convert, or divide for the inverse direction. "
            "observed_at dates the selected observation. Daily market closes use "
            "UTC day-end. Only dated observations qualify. "
            "Missing pairs remain absent."
        ),
    )
