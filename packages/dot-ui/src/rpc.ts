type SerializedError = { message: string; name: string; status?: number; deliveryUnknown?: boolean; retryWithSameRequest?: boolean };
type Packet =
  | { kind: 'request'; id: number; method: string; params: unknown }
  | { kind: 'response'; id: number; value?: unknown; error?: SerializedError }
  | { kind: 'cancel'; id: number }
  | { kind: 'event'; method: string; params: unknown };
export type RpcHandler = (params: unknown, signal: AbortSignal) => unknown | Promise<unknown>;
type Port = Pick<MessagePort, 'postMessage' | 'start' | 'close' | 'addEventListener' | 'removeEventListener'>;
export class DotTransportError extends Error {
  status?: number;
  deliveryUnknown: boolean;
  retryWithSameRequest: boolean;
  constructor(message: string, details: Partial<SerializedError> = {}) {
    super(message);
    this.name = details.name ?? 'DotTransportError';
    this.status = details.status;
    this.deliveryUnknown = details.deliveryUnknown ?? false;
    this.retryWithSameRequest = details.retryWithSameRequest ?? false;
  }
}
function serializeError(error: unknown): SerializedError {
  const e = error as Partial<DotTransportError> | null;
  return { message: e?.message ?? String(error), name: e?.name ?? 'Error', status: e?.status,
    deliveryUnknown: e?.deliveryUnknown, retryWithSameRequest: e?.retryWithSameRequest };
}
export class RpcPeer {
  private nextId = 0;
  private closed = false;
  private pending = new Map<number, { resolve(value: unknown): void; reject(error: unknown): void; cleanup(): void }>();
  private running = new Map<number, AbortController>();
  private port: Port;
  private handlers: Record<string, RpcHandler>;
  private onEvent: (method: string, params: unknown) => void;
  constructor(port: Port, handlers: Record<string, RpcHandler>, onEvent: (method: string, params: unknown) => void = () => {}) {
    this.port = port;
    this.handlers = handlers;
    this.onEvent = onEvent;
    port.addEventListener('message', this.receive);
    port.start();
  }
  request<T = unknown>(method: string, params?: unknown, { signal, timeoutMs = 30000 }: { signal?: AbortSignal; timeoutMs?: number } = {}): Promise<T> {
    if (this.closed || signal?.aborted) return Promise.reject(new DOMException('Dot bridge closed or request aborted', 'AbortError'));
    const id = ++this.nextId;
    return new Promise<T>((resolve, reject) => {
      const cancel = (error: Error) => {
        if (!this.pending.delete(id)) return;
        cleanup();
        this.post({ kind: 'cancel', id });
        reject(error);
      };
      const abort = () => cancel(new DOMException('Dot request aborted', 'AbortError'));
      const timer = setTimeout(() => cancel(new DotTransportError(`Dot ${method} timed out; delivery is unknown`, { deliveryUnknown: method === 'send' })), timeoutMs);
      const cleanup = () => { clearTimeout(timer); signal?.removeEventListener('abort', abort); };
      this.pending.set(id, { resolve: value => resolve(value as T), reject, cleanup });
      signal?.addEventListener('abort', abort, { once: true });
      try { this.post({ kind: 'request', id, method, params }); }
      catch (error) { this.pending.delete(id); cleanup(); reject(error); }
    });
  }
  emit(method: string, params?: unknown): void { this.post({ kind: 'event', method, params }); }
  private post(packet: Packet): void { if (!this.closed) this.port.postMessage(packet); }
  private receive = (event: MessageEvent<unknown>): void => {
    const value = event.data;
    if (this.closed || !value || typeof value !== 'object' || !('kind' in value)) return;
    const packet = value as Packet;
    if (packet.kind === 'event') { if (typeof packet.method === 'string') this.onEvent(packet.method, packet.params); return; }
    if (!Number.isSafeInteger(packet.id) || packet.id <= 0) return;
    if (packet.kind === 'cancel') { this.running.get(packet.id)?.abort(); return; }
    if (packet.kind === 'response') {
      const waiting = this.pending.get(packet.id);
      if (!waiting) return;
      this.pending.delete(packet.id); waiting.cleanup();
      packet.error ? waiting.reject(new DotTransportError(packet.error.message, packet.error)) : waiting.resolve(packet.value);
      return;
    }
    if (packet.kind !== 'request' || typeof packet.method !== 'string' || this.running.has(packet.id)) return;
    const controller = new AbortController();
    this.running.set(packet.id, controller);
    Promise.resolve().then(() => {
      const handler = Object.hasOwn(this.handlers, packet.method) ? this.handlers[packet.method] : undefined;
      if (!handler) throw Error(`Unsupported Dot bridge method: ${packet.method}`);
      if (controller.signal.aborted) throw new DOMException('Request aborted', 'AbortError');
      return handler(packet.params, controller.signal);
    }).then(value => {
      if (!controller.signal.aborted) this.post({ kind: 'response', id: packet.id, value });
    }, error => {
      if (!controller.signal.aborted) this.post({ kind: 'response', id: packet.id, error: serializeError(error) });
    }).catch(() => {}).finally(() => this.running.delete(packet.id));
  };
  close(): void {
    if (this.closed) return;
    this.closed = true;
    this.port.removeEventListener('message', this.receive);
    for (const request of this.pending.values()) { request.cleanup(); request.reject(new DOMException('Dot bridge closed', 'AbortError')); }
    for (const request of this.running.values()) request.abort();
    this.pending.clear(); this.running.clear(); this.port.close();
  }
}
