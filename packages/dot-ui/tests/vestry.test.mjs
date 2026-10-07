import test from 'node:test';
import assert from 'node:assert/strict';
import { projectVestryTranscript, toVestryTextSubmission, describeVestryActivity } from '../dist/sdk/vestry.js';
test('typed answers, permissions and proposals retain their original row and order', () => {
  const rows = [
    { id: 1, role: 'user', content: 'question', timestamp: '2026-09-30', clientUserMessageId: 'stable' },
    { id: 2, role: 'strategist', content: 'not the final document', timestamp: '2026-09-30', document: { blocks: [] }, attribution: { claims: [] }, toolPermissions: [{}], proposalGroups: [{}] },
    { id: 3, role: 'user', content: 'see attachment', timestamp: '2026-09-30', files: [{}] },
  ];
  const result = projectVestryTranscript(rows, 'session', 'actor');
  assert.deepEqual(result.map(r => r.original), rows);
  assert.equal(result[0].message.id, 'stable');
  assert.equal(result[1].kind, 'vestry'); assert.strictEqual(result[1].original.document, rows[1].document);
  assert.deepEqual(result[1].reasons, ['canonical-answer-renderer', 'document', 'attribution', 'proposalGroups', 'toolPermissions']);
  assert.equal(result[2].kind, 'vestry');
});
test('a strategist without a document still belongs to the canonical answer path', () => {
  assert.equal(projectVestryTranscript([{ id: 1, role: 'strategist', content: '', timestamp: '' }], 's', 'a')[0].kind, 'vestry');
});
test('text submission preserves idempotency identity and refuses silent context loss', () => {
  assert.deepEqual(toVestryTextSubmission({ roomId: 's', requestId: 'client-id', text: 'hi' }), { clientUserMessageId: 'client-id', query: 'hi', mentions: [] });
  assert.throws(() => toVestryTextSubmission({ roomId: 's', requestId: 'id', text: 'hi', attachmentIds: ['file'], replyToMessageId: 'target' }), /attachments, reply-context/);
});
test('tool and bookkeeping approvals both map to needs-input, independently', () => {
  assert.equal(describeVestryActivity({ active: true, permissionPending: true }), 'needs-input');
  assert.equal(describeVestryActivity({ active: true, proposalPending: true }), 'needs-input');
  assert.equal(describeVestryActivity({ active: true, failed: true }), 'error');
});
