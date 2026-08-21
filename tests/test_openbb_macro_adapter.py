from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

from vestry.infrastructure.clients.openbb_macro import fetch_openbb_macro_payload


class _Result:
    def __init__(self, frame: pd.DataFrame) -> None:
        self._frame = frame

    def to_df(self) -> pd.DataFrame:
        return self._frame


def _client(*, gdp: object) -> SimpleNamespace:
    return SimpleNamespace(
        economy=SimpleNamespace(
            cpi=MagicMock(
                return_value=_Result(
                    pd.DataFrame(
                        {"value": [0.025]},
                        index=pd.to_datetime(["2026-07-01"]),
                    )
                )
            ),
            gdp=SimpleNamespace(real=gdp),
        ),
        fixedincome=SimpleNamespace(
            government=SimpleNamespace(
                treasury_rates=MagicMock(
                    return_value=_Result(
                        pd.DataFrame(
                            {"year_10": [0.0425]},
                            index=pd.to_datetime(["2026-08-13"]),
                        )
                    )
                )
            )
        ),
    )


def test_openbb_macro_adapter_owns_routes_fields_and_ratio_units() -> None:
    gdp = MagicMock(
        return_value=_Result(
            pd.DataFrame(
                {"real_growth_yoy": [0.018]},
                index=pd.to_datetime(["2026-04-01"]),
            )
        )
    )
    client = _client(gdp=gdp)

    result = fetch_openbb_macro_payload(client)

    assert {
        item["metric_id"]: item["value_ratio"] for item in result["observations"]
    } == pytest.approx(
        {
            "inflation_rate": 0.025,
            "risk_free_rate": 0.0425,
            "gdp_growth": 0.018,
        }
    )
    assert result["provider"] == "openbb"
    assert result["source_issues"] == []
    client.economy.cpi.assert_called_once_with(
        country="united_states",
        transform="yoy",
    )
    gdp.assert_called_once_with(country="united_states")


def test_openbb_macro_adapter_reports_partial_provider_failure() -> None:
    client = _client(gdp=MagicMock(side_effect=RuntimeError("provider failed")))

    result = fetch_openbb_macro_payload(client)

    assert {
        item["metric_id"]: item["value_ratio"] for item in result["observations"]
    } == pytest.approx(
        {
            "inflation_rate": 0.025,
            "risk_free_rate": 0.0425,
        }
    )
    assert result["source_issues"] == [
        "gdp_provider_error",
        "missing_gdp_growth",
    ]


def test_openbb_macro_adapter_preserves_each_observation_date_and_identity() -> None:
    client = SimpleNamespace(
        economy=SimpleNamespace(
            cpi=MagicMock(
                return_value=_Result(
                    pd.DataFrame(
                        {"value": [0.025]},
                        index=pd.to_datetime(["2026-07-01"]),
                    )
                )
            ),
            gdp=SimpleNamespace(
                real=MagicMock(
                    return_value=_Result(
                        pd.DataFrame(
                            {
                                "period": ["2026-04-01"],
                                "real_growth_yoy": [0.018],
                            }
                        )
                    )
                )
            ),
        ),
        fixedincome=SimpleNamespace(
            government=SimpleNamespace(
                treasury_rates=MagicMock(
                    return_value=_Result(
                        pd.DataFrame(
                            {
                                "date": ["2026-08-13"],
                                "year_10": [0.0425],
                            }
                        )
                    )
                )
            )
        ),
    )

    result = fetch_openbb_macro_payload(client)

    assert result["observations"] == [
        {
            "metric_id": "inflation_rate",
            "value_ratio": 0.025,
            "unit": "ratio",
            "entity_id": "country:US",
            "observation_date": "2026-07-01",
            "provider": "openbb",
            "source_key": "cpi_yoy_us",
        },
        {
            "metric_id": "risk_free_rate",
            "value_ratio": 0.0425,
            "unit": "ratio",
            "entity_id": "instrument:US10Y",
            "observation_date": "2026-08-13",
            "provider": "openbb",
            "source_key": "treasury_10y_us",
        },
        {
            "metric_id": "gdp_growth",
            "value_ratio": 0.018,
            "unit": "ratio",
            "entity_id": "country:US",
            "observation_date": "2026-04-01",
            "provider": "openbb",
            "source_key": "gdp_real_growth_yoy_us",
        },
    ]
    assert "cpi_latest" not in result
    assert "treasury_10y" not in result
    assert "gdp_latest" not in result
