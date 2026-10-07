import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { MessageChannel } from 'node:worker_threads';
import { createDotFrame, BRIDGE_ID } from '../dist/sdk/frame.js';
import { RpcPeer } from '../dist/sdk/rpc.js';
const require = createRequire(new URL('../../../frontend/package.json', import.meta.url));
const { JSDOM } = require('jsdom');

test('frame handshake checks both origin and source, disposes subscription and aborts host work', async () => {
  const dom = new JSDOM('<main></main>', { url: 'http://localhost:5173/chat' });
  const previous = { window: globalThis.window, document: globalThis.document, MessageChannel: globalThis.MessageChannel };
  globalThis.window = dom.window; globalThis.document = dom.window.document; globalThis.MessageChannel = MessageChannel;
  let subscriptions = 0, cancelled, remote, remoteConnected = false;
  const aborted = new Promise(resolve => { cancelled = resolve; });
  const transport = {
    getRoom: (id, { signal }) => new Promise(resolve => { signal.addEventListener('abort', () => { cancelled(); resolve({ room: null }); }, { once: true }); }),
    subscribe: (listener, connected) => { subscriptions++; connected(false); return () => { subscriptions--; }; },
  };
  const handle = createDotFrame(dom.window.document.querySelector('main'), {
    runtimeUrl: '/dot-ui/frame.html', options: { mode: 'chat', roomId: 'r', accountUserId: 'a' }, transport,
  });
  handle.element.contentWindow.postMessage = (packet, origin, ports) => {
    assert.equal(origin, 'http://localhost:5173');
    remoteConnected = true;
    remote = new RpcPeer(ports[0], { mount: () => {}, updateOptions: () => {} });
  };
  const hello = (source, origin) => dom.window.dispatchEvent(new dom.window.MessageEvent('message', { source, origin, data: { bridge: BRIDGE_ID, type: 'hello' } }));
  try {
    hello(handle.element.contentWindow, 'https://wrong.example'); hello(dom.window, 'http://localhost:5173');
    assert.equal(remoteConnected, false);
    hello(handle.element.contentWindow, 'http://localhost:5173');
    await handle.ready; assert.equal(subscriptions, 1);
    // A call owned by the source renderer must be aborted when its host container disappears.
    const pending = remote.request('getRoom', 'r');
    void pending.catch(() => {});
    await new Promise(resolve => setTimeout(resolve, 20));
    handle.destroy(); handle.destroy(); await aborted;
    assert.equal(subscriptions, 0); assert.equal(dom.window.document.querySelectorAll('iframe').length, 0);
    await assert.rejects(handle.setDraft('after removal'), { name: 'AbortError' });
  } finally {
    handle.destroy(); remote?.close(); dom.window.close(); Object.assign(globalThis, previous);
  }
});
test('cross-origin runtime URLs and chat without a transport fail before creating a frame', () => {
  const dom = new JSDOM('<main></main>', { url: 'http://localhost:5173/chat' });
  const previous = { window: globalThis.window, document: globalThis.document };
  globalThis.window = dom.window; globalThis.document = dom.window.document;
  try {
    assert.throws(() => createDotFrame(dom.window.document.querySelector('main'), { runtimeUrl: 'https://example.com/frame.html', options: { mode: 'character' } }), /same origin/);
    assert.throws(() => createDotFrame(dom.window.document.querySelector('main'), { runtimeUrl: '/dot-ui/frame.html', options: { mode: 'chat' } }), /explicit transport/);
    assert.equal(dom.window.document.querySelectorAll('iframe').length, 0);
  } finally { dom.window.close(); Object.assign(globalThis, previous); }
});
