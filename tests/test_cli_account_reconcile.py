from __future__ import annotations

import json
from decimal import Decimal

from vestry.cli import accounts


def test_reconcile_target_file_uses_explicit_account_ids(tmp_path) -> None:
    account_id = "00000000-0000-0000-0000-000000000002"
    target_file = tmp_path / "targets.json"
    target_file.write_text(
        json.dumps(
            {
                "targets": [
                    {
                        "account_id": account_id,
                        "amount": "123.45",
                        "currency": "hkd",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    assert accounts._load_reconcile_targets(target_file) == {
        account_id: (Decimal("123.45"), "HKD")
    }
