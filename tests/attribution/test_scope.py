from datetime import date

import pytest

from vestry.attribution.scope import (
    canonical_scope_payload, formula_evidence_scope_payload,
    formula_scope_payload, scope_fingerprint, scope_payload_with_fingerprint,
)
from vestry.ledger.analysis_scope import FinancialAnalysisScope
from vestry.ledger.cashflow_windows import CashFlowWindow


def scope(**values):
    return scope_payload_with_fingerprint({'ledger_id': 'ledger-a', **values})


def test_query_scope_uses_full_canonical_hash():
    query = FinancialAnalysisScope.create(
        ledger_id='ledger-a', window=CashFlowWindow.resolve(
            mode='complete_months', months=3, as_of=date(2026, 7, 28)),
        reporting_currency='HKD', timezone='Asia/Hong_Kong',
    ).metadata()
    assert len(query['scope_fingerprint']) == 64
    assert formula_scope_payload([query]) == query


@pytest.mark.parametrize('fingerprint', ['0' * 64, '0' * 24, '0' * 12])
def test_invalid_or_truncated_hash_is_rejected(fingerprint):
    item = scope(period='2026-07')
    item['scope_fingerprint'] = fingerprint
    with pytest.raises(ValueError, match='fingerprint is invalid'):
        formula_scope_payload([item])


def test_composition_preserves_distinct_queries_and_flattens_repeated_inputs():
    first, second = scope(period='2026-06', accounts=['a']), scope(period='2026-07', accounts=['b'])
    composed = formula_scope_payload([first, second])
    assert composed['scope_kind'] == 'formula_composition'
    assert composed['ledger_id'] == 'ledger-a'
    assert {item['period'] for item in composed['input_scopes']} == {'2026-06', '2026-07'}
    assert formula_scope_payload([composed, first, second]) == composed
    assert composed['scope_fingerprint'] == scope_fingerprint(composed)


def test_composition_cannot_combine_different_ledgers():
    with pytest.raises(ValueError, match='one ledger'):
        formula_scope_payload([scope(period='2026-06'), scope(ledger_id='ledger-b')])


def test_evidence_composition_retains_user_threshold_without_inventing_query():
    item = scope(period='2026-07')
    result = formula_evidence_scope_payload([
        {'semantic_role': 'observation', 'scope_payload': canonical_scope_payload(item),
         'scope_fingerprint': item['scope_fingerprint']},
        {'semantic_role': 'policy_threshold', 'source_authority': 'user_current_turn'},
    ])
    assert result['input_scopes'] == [canonical_scope_payload(item)]
    assert result['unscoped_parameters'] == ['policy_threshold']


def test_unattributed_observation_cannot_gain_scope_by_composition():
    item = scope(period='2026-07')
    with pytest.raises(ValueError, match='scoped and unscoped'):
        formula_evidence_scope_payload([
            {'scope_payload': canonical_scope_payload(item), 'scope_fingerprint': item['scope_fingerprint']},
            {'semantic_role': 'observation'},
        ])
