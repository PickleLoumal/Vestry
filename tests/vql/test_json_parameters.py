from datetime import date

import pytest
from pydantic import ValidationError

from vestry.application.services.ledger_commands.service import LedgerCommandService
from vestry.application.services.vql_commands import build_command_executor
from vestry.vql.contracts import Write


@pytest.mark.parametrize("direct", [False, True])
def test_account_json_dates_preserve_other_strict_fields(direct):
    executor = build_command_executor(None) if direct else None

    def parse(request):
        return (
            executor.bind(Write.model_validate(request), None)
            if direct
            else LedgerCommandService(None).parse(request)
        )

    fields = {"opening_balance_as_of": "2026-01-02", "notes": None}
    request = {
        "domain": "account",
        "action": "change",
        "parameters": {"action": "update", "account_id": "account", "fields": fields},
    }
    parameters = parse(request)[-1]
    assert parameters.root.fields.opening_balance_as_of == date(2026, 1, 2)
    assert parameters.root.fields.model_fields_set == {"opening_balance_as_of", "notes"}
    assert parameters.root.fields.notes is None

    fields["include_net_worth"] = "false"
    with pytest.raises(ValidationError, match="bool_type"):
        parse(request)
    fields.pop("include_net_worth")
    fields["opening_balance_as_of"] = "2026-02-30"
    with pytest.raises(ValidationError, match="date_parsing"):
        parse(request)
