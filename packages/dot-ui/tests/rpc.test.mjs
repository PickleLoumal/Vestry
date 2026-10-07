import test from 'node:test';
import assert from 'node:assert/strict';
import { MessageChannel } from 'node:worker_threads';
import { RpcPeer, DotTransportError } from '../dist/sdk/rpc.js';

function pair(handlers = {}) { const channel = new MessageChannel(); return [new RpcPeer(channel.port1, {}), new RpcPeer(channel.port2, handlers)]; }
test('concurrent requests retain identity and complete out of order', async () => {
  const [a, b] = pair({ echo: async ({ value, delay }) => { await new Promise(r => setTimeout(r, delay)); return value; } });
  try { assert.deepEqual(await Promise.all([a.request('echo', { value: 'first', delay: 20 }), a.request('echo', { value: 'second', delay: 1 })]), ['first', 'second']); }
  finally { a.close(); b.close(); }
});
test('delivery uncertainty and same-request retry flags survive the bridge', async () => {
  const [a, b] = pair({ send: () => { throw new DotTransportError('unconfirmed', { status: 408, deliveryUnknown: true, retryWithSameRequest: true }); } });
  try { await assert.rejects(a.request('send'), e => e.status === 408 && e.deliveryUnknown && e.retryWithSameRequest); }
  finally { a.close(); b.close(); }
});
test('abort propagates to the host operation, with no late settlement', async () => {
  let started, aborted;
  const running = new Promise(r => { started = r; }), cancelled = new Promise(r => { aborted = r; });
  const [a, b] = pair({ send: (params, signal) => { started(); return new Promise(resolve => signal.addEventListener('abort', () => { aborted(); resolve('late'); }, { once: true })); } });
  try {
    const controller = new AbortController();
    const request = a.request('send', {}, { signal: controller.signal });
    await running; controller.abort(); await assert.rejects(request, { name: 'AbortError' }); await cancelled;
  } finally { a.close(); b.close(); }
});
test('closing a frame rejects all pending operations and is idempotent', async () => {
  const [a, b] = pair({ wait: () => new Promise(() => {}) });
  const request = a.request('wait'); a.close(); a.close();
  await assert.rejects(request, { name: 'AbortError' }); b.close();
});
test('timeouts cancel remote work and mark send delivery as unknown', async () => {
  const [a, b] = pair({ send: () => new Promise(() => {}) });
  try { await assert.rejects(a.request('send', {}, { timeoutMs: 15 }), e => e.deliveryUnknown && !e.retryWithSameRequest); }
  finally { a.close(); b.close(); }
});
test('unknown methods and inherited object names cannot execute', async () => {
  const [a, b] = pair({});
  try { await assert.rejects(a.request('constructor'), /Unsupported/); }
  finally { a.close(); b.close(); }
});
