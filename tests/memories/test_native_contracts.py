"""Native file/lease/wire boundaries; real-service acceptance is in artifacts."""
import json
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from vestry.memories.citations import split_citation
from vestry.memories.config import MemoryConfig
from vestry.memories.contracts import ListArguments, NoteArguments, ReadArguments, SearchArguments
from vestry.memories.local import LocalMemories
from vestry.memories.store import MemoryStore
from vestry.memories.tools import memory_tools
from vestry.orchestrator.tool_pool import ToolRegistry, compile_tool_execution_snapshot
from vestry.runtime.contracts import FinalResponseIdentity


def test_memory_projection_preserves_facts_without_reusing_authoring_handles():
    from vestry.memories.history import _evidence_descriptions, _durable_evidence
    output = {'evidence': [
        {'ref': 'v2', 'label': 'Monthly Income: 2026-07', 'value': '33,038.00 HKD',
         'value_marker': '[33,038.00 HKD](value:v2)', 'temporal_scope': '2026-07'},
        {'evidence_ref': 'v3', 'key': 'income_diff', 'value': '-30715.60', 'currency': 'HKD',
         'value_marker': '[-30,715.60 HKD](value:v3)',
         'calculation': {'expression': 'x0 - x1', 'inputs': [{'evidence_ref': 'v2'}]}},
    ], 'description': 'GPT v2; API v3'}
    references = {}
    _evidence_descriptions(json.dumps(output), references)
    projected = _durable_evidence(output, references)
    assert projected['description'] == 'GPT v2; API v3'
    assert projected['evidence'][0]['value'] == '33,038.00 HKD'
    assert projected['evidence'][0]['temporal_scope'] == '2026-07'
    assert projected['evidence'][1]['value'] == '-30715.60'
    assert projected['evidence'][1]['calculation']['expression'] == 'x0 - x1'
    assert 'Monthly Income: 2026-07' in projected['evidence'][1]['calculation']['inputs'][0]['evidence_ref']
    assert all('value_marker' not in cell for cell in projected['evidence'])
    assert output['evidence'][0]['ref'] == 'v2'  # original transcript is not mutated


def test_citation_json_round_trip_survives_strict_final_identity():
    visible, citation = split_citation('Answer<oai-mem-citation><citation_entries>MEMORY.md:1-3|note=[source]</citation_entries><rollout_ids>1064d103-652f-4340-b38a-0b390b10a71e</rollout_ids></oai-mem-citation>')
    assert visible == 'Answer'
    wire = dict(response_id=None, item_id='a', output_index=0, provider_turn=0,
                phase='final_answer', memory_citation=citation.model_dump(mode='json'))
    identity = FinalResponseIdentity.model_validate(json.loads(json.dumps(wire)), strict=True)
    assert identity.memory_citation == citation
    assert identity.memory_citation.thread_ids() == ['1064d103-652f-4340-b38a-0b390b10a71e']


def test_native_note_read_search_page_and_duplicate(tmp_path):
    files = LocalMemories(tmp_path)
    note = NoteArguments(filename='2026-09-30T12-00-00-development.md', note='root cause\r\ne2e first\r\n')
    assert files.add_ad_hoc_note(note) == {}
    path = 'extensions/ad_hoc/notes/' + note.filename
    assert files.read(ReadArguments(path=path, line_offset=2, max_lines=1)) == {
        'path': path, 'start_line_number': 2, 'content': 'e2e first\r\n', 'truncated': False,
    }
    assert files.search(SearchArguments(queries=['root', 'first'], match_mode={'type': 'all_within_lines', 'line_count': 2}))['matches'][0]['matched_queries'] == ['root','first']
    assert files.list(ListArguments(path='extensions/ad_hoc/notes', max_results=0))['entries'][0]['path'] == path
    with pytest.raises(ValueError, match='already exists'):
        files.add_ad_hoc_note(note)
    assert files.read(ReadArguments(path=path))['content'] == note.note


def test_native_output_schema_is_declarative_without_second_validator(tmp_path):
    service = SimpleNamespace(config=MemoryConfig(dedicated_tools=True), files=lambda _:LocalMemories(tmp_path))
    definitions = memory_tools(service)
    compiled = compile_tool_execution_snapshot(ToolRegistry(tool_defs=definitions))
    assert len(compiled.provider_tools()) == 4
    note = definitions[-1]
    assert note.results.validate_output is None
    Draft202012Validator(dict(note.results.output_schema)).validate({})
    # Codex keeps output_schema internal; it is not sent as a function field.
    assert 'output_schema' not in note.render_tool()


@pytest.mark.asyncio
async def test_native_handlers_accept_executor_call_identity(tmp_path):
    from vestry.orchestrator.runtime_context import set_runtime_identity
    async def add_note(_user_id, note):
        return LocalMemories(tmp_path).add_ad_hoc_note(note)
    service = SimpleNamespace(config=MemoryConfig(dedicated_tools=True),
                              files=lambda _: LocalMemories(tmp_path), add_ad_hoc_note=add_note)
    definitions = {tool.name: tool for tool in memory_tools(service)}
    with set_runtime_identity(user_id='owner', session_id='thread'):
        assert await definitions['memories_add_ad_hoc_note'].custom_handler(
            {'filename': '2026-09-30T12-00-00-preference.md', 'note': 'E2E first'},
            call_id='note-call',
        ) == {}
        result = await definitions['memories_search'].custom_handler(
            {'queries': ['E2E']}, call_id='read-call',
        )
    assert result['matches'][0]['content'] == 'E2E first'


def test_durable_lease_reclaim_rejects_old_worker_and_preserves_cooldown(tmp_path):
    now = [100000]
    path = tmp_path/'memory.sqlite'
    first = MemoryStore(path, clock=lambda:now[0])
    claim = first.claim_stage1('thread','worker-a',90000,max_running_jobs=2)
    assert claim.status == 'claimed'
    restarted = MemoryStore(path, clock=lambda:now[0])
    assert restarted.claim_stage1('thread','worker-b',90000,max_running_jobs=2).status == 'skipped_running'
    now[0] += 3601
    replacement = restarted.claim_stage1('thread','worker-b',90000,max_running_jobs=2)
    assert replacement.status == 'claimed'
    assert first.finish_stage1('thread',claim.ownership_token,90000,summary='stale',slug='stale') is False
    assert restarted.finish_stage1('thread',replacement.ownership_token,90000,summary='source',slug='source')
    phase2 = restarted.claim_phase2('consolidator')
    assert phase2.status == 'claimed'
    selected=[{'thread_id':'thread','source_updated_at':90000}]
    assert restarted.finish_phase2(phase2.ownership_token,90000,selected)
    restarted.enqueue_consolidation()
    assert restarted.claim_phase2('next-worker').status != 'claimed'
    now[0] += 6*3600
    assert restarted.claim_phase2('next-worker').status == 'claimed'


def test_explicit_edit_bypasses_success_cooldown_but_not_active_worker(tmp_path):
    store = MemoryStore(tmp_path / 'memory.sqlite', clock=lambda: 100000)
    first = store.claim_phase2('background')
    assert store.claim_phase2('user-edit', user_requested=True).status == 'skipped_running'
    assert store.finish_phase2(first.ownership_token, 0, [])
    assert store.claim_phase2('background').status == 'skipped_cooldown'
    edit = store.claim_phase2('user-edit', user_requested=True)
    assert edit.status == 'claimed'
    assert store.claim_phase2('second-edit', user_requested=True).status == 'skipped_running'
    assert store.finish_phase2(edit.ownership_token, 0, [])
    assert store.claim_phase2('background').status == 'skipped_cooldown'
