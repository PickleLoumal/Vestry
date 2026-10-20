from concurrent.futures import ThreadPoolExecutor

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from vestry.orchestrator.schema_validation import check_tool_schema


def outcome(check, schema):
    try:
        check(schema)
    except SchemaError:
        return True
    return None


@pytest.mark.parametrize('schema', [
    True, False, {}, {'type': 'object'}, {'type': ['null', 'string']},
    {'type': 'invalid'}, {'type': ['string', 'string']},
    {'properties': {'nested': {'type': 'invalid'}}},
    {'$defs': {'child': {'minimum': 'not a number'}}},
    {'allOf': [{'type': 'object'}, {'properties': {'a': {'type': 42}}}]},
    {'required': ['a', 'a']}, {'required': 42}, {'minimum': 1.5},
    {'exclusiveMinimum': True}, {'multipleOf': 0}, {'minLength': -1},
    {'pattern': '['}, {'$id': 'not a uri with spaces'},
    {'$anchor': 'bad anchor'}, {'$dynamicAnchor': 'bad anchor'},
    {'$dynamicRef': '#node'}, {'$ref': '#/$defs/node', '$defs': {'node': True}},
    {'unevaluatedProperties': False}, {'prefixItems': [True, {'type': 'number'}]},
    {'prefixItems': []}, {'dependentRequired': {'a': ['b', 'b']}},
    {'contentSchema': {'type': 'bad'}}, {'if': {'type': 'bad'}, 'then': False},
    {'additionalProperties': {'properties': {'nested': {'type': 'bad'}}}},
])
def test_complete_meta_schema_acceptance_matches_upstream(schema):
    assert outcome(check_tool_schema, schema) == outcome(
        Draft202012Validator.check_schema, schema
    )


def test_validation_calls_do_not_share_resolvers_or_verdicts():
    schemas = [{'properties': {'x': {'type': kind}}}
               for kind in ['string', 'bad', 'integer', 'bad'] * 8]
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda s: outcome(check_tool_schema, s), schemas))
    assert results == [outcome(Draft202012Validator.check_schema, s) for s in schemas]



def test_nested_failure_keeps_schema_error_path():
    with pytest.raises(SchemaError) as failure:
        check_tool_schema({"properties": {"x": {"type": "bad"}}})
    assert list(failure.value.path) == ["properties", "x", "type"]
