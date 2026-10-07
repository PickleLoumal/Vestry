import test from 'node:test';
import assert from 'node:assert/strict';
import { createDemoTransport } from '../examples/fixture.mjs';
test('fixture requests use the same receipt for retry; cursors do not duplicate or silently restart', async () => {
  const fixture = createDemoTransport(), signal = new AbortController().signal;
  const request = { roomId: 'demo', requestId: 'stable-request', text: 'hello' };
  try {
    const [first, duplicate] = await Promise.all([fixture.transport.send(request, {}, { signal }), fixture.transport.send(request, { retry: true }, { signal })]);
    assert.equal(first.id, duplicate.id);
    const page = await fixture.transport.messages('demo', { limit: 1 });
    assert.equal(page.messages[0].id, 'stable-request'); assert.ok(page.before);
    const older = await fixture.transport.messages('demo', { cursor: page.before });
    assert.equal(older.messages.length, 2);
    assert.equal((await fixture.transport.messages('demo', { after: older.messages.at(-1).id })).messages.length, 1);
    await assert.rejects(fixture.transport.messages('demo', { cursor: 'missing' }), /Unknown/);
  } finally { fixture.dispose(); }
});
test('fixture teardown cancels an in-flight send before any optimistic item can settle', async () => {
  const fixture = createDemoTransport();
  const request = fixture.transport.send({ roomId: 'demo', requestId: 'cancelled', text: 'hello' }, {}, { signal: new AbortController().signal });
  fixture.dispose(); await assert.rejects(request, { name: 'AbortError' });
});
