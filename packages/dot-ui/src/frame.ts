import type { DotEvent, DotFrameHandle, DotFrameOptions, DotOptions, MessageQuery, SendRequest } from './contracts.js';
import { RpcPeer } from './rpc.js';

export const BRIDGE_ID = 'vestry-dot-ui/1';
export function createDotFrame(container: HTMLElement, config: DotFrameOptions): DotFrameHandle {
  const url = new URL(config.runtimeUrl, window.location.href);
  if (url.origin !== window.location.origin) throw Error('Dot runtime must be served on the same origin as Vestry');
  if (config.options.mode === 'chat' && !config.transport) throw Error('DotChat requires an explicit transport');
  const element = document.createElement('iframe');
  element.title = config.title ?? (config.options.mode === 'chat' ? 'Dot chat' : 'Dot character');
  element.style.cssText = 'display:block;width:100%;height:100%;border:0';
  element.src = url.href;
  let peer: RpcPeer | undefined;
  let unsubscribe: (() => void) | undefined;
  let closed = false;
  let resolveReady!: () => void;
  let rejectReady!: (error: unknown) => void;
  const ready = new Promise<void>((resolve, reject) => { resolveReady = resolve; rejectReady = reject; });
  // Consumers may attach their handler after creation; suppress an unhandled rejection meanwhile.
  void ready.catch(() => {});
  const timeout = setTimeout(() => { fail(Error('Dot runtime did not connect within 30 seconds')); }, 30000);
  function fail(error: unknown) {
    rejectReady(error);
    config.onEvent?.({ type: 'error', message: String((error as Error)?.message ?? error) });
    destroy();
  }
  function destroy() {
    if (closed) return;
    closed = true; clearTimeout(timeout);
    window.removeEventListener('message', connect);
    element.removeEventListener('load', loaded);
    unsubscribe?.(); unsubscribe = undefined;
    peer?.close(); peer = undefined;
    rejectReady(new DOMException('Dot frame removed', 'AbortError'));
    element.remove();
  }
  let loadSeen = false;
  function loaded() {
    if (loadSeen) fail(Error('Dot runtime navigated; remount it with a fresh transport subscription'));
    loadSeen = true;
  }
  function connect(event: MessageEvent) {
    if (closed || event.source !== element.contentWindow || event.origin !== url.origin || event.data?.bridge !== BRIDGE_ID || event.data?.type !== 'hello') return;
    if (peer) return;
    const transport = config.transport;
    const channel = new MessageChannel();
    peer = new RpcPeer(channel.port1, {
      getRoom: (params, signal) => transport!.getRoom(params as string, { signal }),
      messages: (params, signal) => { const [id, query] = params as [string, MessageQuery]; return transport!.messages(id, query, { signal }); },
      send: (params, signal) => { const [request, options] = params as [SendRequest, { retry?: boolean }]; return transport!.send(request, options, { signal }); },
      markRead: (params, signal) => transport!.markRead(params as string, { signal }),
      sendTyping: (params, signal) => { const [id, typing] = params as [string, boolean]; return transport!.sendTyping(id, typing, { signal }); },
      react: (params, signal) => { const [id, messageId, emoji] = params as [string, string, string | null]; return transport!.react(id, messageId, emoji, { signal }); },
    }, (method, params) => {
      if (method === 'event') config.onEvent?.(params as DotEvent);
    });
    element.contentWindow!.postMessage({ bridge: BRIDGE_ID, type: 'connect' }, url.origin, [channel.port2]);
    void peer.request('mount', config.options, { timeoutMs: 30000 }).then(() => {
      if (closed) return;
      clearTimeout(timeout);
      unsubscribe = transport?.subscribe(update => peer?.emit('update', update), value => peer?.emit('subscribed', value));
      resolveReady();
    }).catch(fail);
  }
  window.addEventListener('message', connect);
  element.addEventListener('load', loaded);
  container.append(element);
  async function command<T>(method: string, params?: unknown): Promise<T> {
    await ready;
    if (closed || !peer) throw new DOMException('Dot frame removed', 'AbortError');
    return peer.request<T>(method, params);
  }
  return { element, ready, destroy,
    update: (options: Partial<Pick<DotOptions, 'colorMode' | 'active' | 'character'>>) => command('updateOptions', options),
    setDraft: text => command('setDraft', text), sendDraft: () => command('sendDraft'),
    reaction: () => command('reaction'), replay: () => command('replay'),
  };
}
