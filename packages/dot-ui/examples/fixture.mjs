const delay = (ms, signal) => new Promise((resolve, reject) => {
  if (signal.aborted) return reject(new DOMException('Request aborted', 'AbortError'));
  const abort = () => { clearTimeout(timer); reject(new DOMException('Request aborted', 'AbortError')); };
  const timer = setTimeout(() => { signal.removeEventListener('abort', abort); resolve(); }, ms);
  signal.addEventListener('abort', abort, { once: true });
});
export function createDemoTransport() {
  let sequence = 0, typing = false, failNext = false, closed = false;
  const listeners = new Set(), timers = new Set(), operations = new Set();
  const receipts = new Map(), inFlight = new Map();
  const make = (text, self = false, id = `demo-${++sequence}`) => ({ id, roomId: 'demo', role: 'user', self,
    senderId: self ? 'me' : 'dot', senderName: self ? 'You' : 'dot', senderAeonId: self ? null : 'demo-dot',
    text, preview: text, createdAt: new Date().toISOString(), updatedAt: '', deletedAt: '', externalSource: null,
    attachments: [], reactions: [], deliveryState: '', deliveryError: '', requestId: self ? id : '', replyTo: null });
  let records = [make('Hey, I’m your dot.'), make('What would you like to work on together?')];
  const initialMessages = [...records];
  const emit = update => { if (!closed) for (const listener of listeners) listener({ receivedAt: Date.now(), roomId: 'demo', ...update }); };
  const schedule = (fn, ms) => { const timer = setTimeout(() => { timers.delete(timer); if (!closed) fn(); }, ms); timers.add(timer); };
  const setTyping = value => { typing = value; emit({ type: 'typing', accountUserId: 'dot', typing }); };
  const receive = (text = 'I’m here. What’s on your mind?') => {
    const message = make(text); records.push(message); typing = false;
    emit({ type: 'message-added', accountUserId: 'dot', messageId: message.id });
  };
  const room = { id: 'demo', type: 'DM', aeon_id: 'demo-dot', lifecycleState: 'active',
    members: [{ id: 'me', name: 'You', aeon_id: null }, { id: 'dot', name: 'dot', aeon_id: 'demo-dot' }],
    latestMessages: [], unread: false, lastReadAt: '', assistantParticipant: false };
  const transport = {
    async getRoom() { return { room }; },
    async messages(id, query) {
      let found = records;
      if (query.after) { const index = found.findIndex(m => m.id === query.after); if (index < 0) throw Error('Unknown after cursor'); found = found.slice(index + 1); }
      const before = query.before ?? query.cursor;
      if (before) { const index = found.findIndex(m => m.id === before); if (index < 0) throw Error('Unknown before cursor'); found = found.slice(0, index); }
      const page = found.slice(-(query.limit ?? 32));
      return { messages: page, before: page.length < found.length ? page[0].id : null, after: null };
    },
    async send(request, options, context) {
      if (closed) throw new DOMException('Demo disposed', 'AbortError');
      if (receipts.has(request.requestId)) return receipts.get(request.requestId);
      if (inFlight.has(request.requestId)) return inFlight.get(request.requestId);
      const work = (async () => {
        const operation = new AbortController(); operations.add(operation);
        const abort = () => operation.abort(); context.signal.addEventListener('abort', abort, { once: true });
        if (context.signal.aborted) operation.abort();
        try {
          await delay(850, operation.signal);
          if (failNext) { failNext = false; throw Object.assign(new Error('Demo send rejected'), { status: 503 }); }
          const quoted = records.find(m => m.id === request.replyToMessageId);
          const message = { ...make(request.text, true, request.requestId), replyTo: quoted ? { messageId: quoted.id, text: quoted.text, author: quoted.senderName } : null };
          records.push(message); receipts.set(request.requestId, message);
          schedule(() => setTyping(true), 100); schedule(() => receive(), 2300);
          return message;
        } finally { context.signal.removeEventListener('abort', abort); operations.delete(operation); }
      })();
      inFlight.set(request.requestId, work);
      try { return await work; } finally { inFlight.delete(request.requestId); }
    },
    async markRead() {}, async sendTyping() {},
    async react(id, messageId, emoji) {
      const reactions = emoji ? [{ emoji, count: 1, reacted: true, accountUserIds: ['me'] }] : [];
      records = records.map(m => m.id === messageId ? { ...m, reactions } : m);
      return reactions;
    },
    subscribe(listener, connected) { listeners.add(listener); connected(true); return () => { listeners.delete(listener); connected(false); }; },
  };
  return { transport, initialMessages, receive, toggleTyping() { setTyping(!typing); return typing; },
    failNext() { failNext = true; },
    dispose() { closed = true; for (const timer of timers) clearTimeout(timer); timers.clear(); for (const operation of operations) operation.abort(); operations.clear(); listeners.clear(); },
  };
}
