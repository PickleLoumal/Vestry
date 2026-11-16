export type ChatThreadRole = 'owner' | 'follower'

export interface ChatThreadIntent<TPayload = unknown> {
  kind: string
  payload: TPayload
}

interface CoordinationEnvelope {
  actorId: string
  senderId: string
  threadId: string
  type:
    | 'owner-available'
    | 'owner-heartbeat'
    | 'owner-released'
    | 'intent'
    | 'intent-result'
    | 'thread-frame'
    | 'snapshot-request'
    | 'snapshot-result'
  intentId?: string
  targetId?: string
  intent?: ChatThreadIntent
  result?: unknown
  error?: string
  errorCode?: string
  frame?: unknown
  snapshot?: unknown
  forceReplay?: boolean
}

interface OwnerLease {
  release: () => void
  task: Promise<void>
}

interface PendingReply {
  threadId: string
  resolve: (value: unknown) => void
  reject: (error: Error) => void
  timeoutId: ReturnType<typeof setTimeout>
}

const CHANNEL_PREFIX = 'vestry-chat-thread-coordination'
const OWNER_LOCK_PREFIX = 'vestry-chat-thread-owner'
const SEND_LOCK_PREFIX = 'vestry-chat-queued-follow-up-send'
const REPLY_TIMEOUT_MS = 15_000
const OWNER_HEARTBEAT_MS = 1_500
const OWNER_UNAVAILABLE_AFTER_MS = 4_500
const CRITICAL_INTENT_KINDS = new Set([
  'submit',
  'interrupt',
  'steer-queued',
  'retry-queued',
  'resume-queue',
])

const errorMessage = (error: unknown): string =>
  error instanceof Error ? error.message : 'Thread owner operation failed.'

class ThreadOwnerUnavailableError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'ThreadOwnerUnavailableError'
  }
}

/**
 * Browser-process equivalent of Codex desktop's thread stream owner/follower
 * coordinator. One window holds the Web Lock for a thread; every other window
 * forwards mutations to that owner and consumes its canonical frames.
 */
export class ChatWindowCoordinator {
  private readonly windowId = crypto.randomUUID()
  private actorId: string | null = null
  private channel: BroadcastChannel | null = null
  private readonly roles = new Map<string, ChatThreadRole>()
  private readonly leases = new Map<string, OwnerLease>()
  private readonly elections = new Map<string, Promise<ChatThreadRole>>()
  private readonly pendingReplies = new Map<string, PendingReply>()
  private readonly intentChains = new Map<string, Promise<void>>()
  private readonly ownerLastSeenAt = new Map<string, number>()
  private readonly frameListeners = new Set<(threadId: string, frame: unknown) => void>()
  private readonly roleListeners = new Set<
    (threadId: string, role: ChatThreadRole | null) => void
  >()
  private intentHandler: ((threadId: string, intent: ChatThreadIntent) => Promise<unknown>) | null =
    null
  private snapshotProvider: ((threadId: string, forceReplay?: boolean) => unknown) | null = null
  private heartbeatTimer: ReturnType<typeof setInterval> | null = null

  private cleanupTask: Promise<void> = Promise.resolve()
  private lifecycleVersion = 0

  async bindActor(actorId: string | null): Promise<void> {
    await this.cleanupTask
    if (actorId === this.actorId) return
    const version = this.endBinding()
    await this.releaseAllThreads()
    if (version !== this.lifecycleVersion) return
    this.channel?.close()
    this.channel = null
    if (this.heartbeatTimer) clearInterval(this.heartbeatTimer)
    this.heartbeatTimer = null
    this.actorId = actorId
    this.roles.clear()
    this.ownerLastSeenAt.clear()
    if (!actorId) return
    if (
      typeof BroadcastChannel === 'undefined' ||
      typeof navigator === 'undefined' ||
      !navigator.locks
    ) {
      throw new Error('Chat window coordination requires BroadcastChannel and Web Locks.')
    }
    const channel = new BroadcastChannel(`${CHANNEL_PREFIX}:${actorId}`)
    channel.onmessage = (event: MessageEvent<CoordinationEnvelope>) => {
      this.handleEnvelope(event.data)
    }
    this.channel = channel
    this.heartbeatTimer = setInterval(() => {
      this.heartbeatAndRecoverUnavailableOwners()
    }, OWNER_HEARTBEAT_MS)
  }

  setIntentHandler(
    handler: (threadId: string, intent: ChatThreadIntent) => Promise<unknown>
  ): void {
    this.intentHandler = handler
  }

  setSnapshotProvider(provider: (threadId: string, forceReplay?: boolean) => unknown): void {
    this.snapshotProvider = provider
  }

  subscribeFrames(listener: (threadId: string, frame: unknown) => void): () => void {
    this.frameListeners.add(listener)
    return () => this.frameListeners.delete(listener)
  }

  subscribeRoles(listener: (threadId: string, role: ChatThreadRole | null) => void): () => void {
    this.roleListeners.add(listener)
    return () => this.roleListeners.delete(listener)
  }

  isOwner(threadId: string): boolean {
    return this.roles.get(threadId) === 'owner'
  }

  async ensureThreadRole(threadId: string): Promise<ChatThreadRole> {
    if (!this.actorId || !this.channel || typeof navigator === 'undefined' || !navigator.locks) {
      throw new Error('Chat window coordination is not bound to an authenticated actor.')
    }
    const currentRole = this.roles.get(threadId)
    if (currentRole === 'owner') return 'owner'
    if (currentRole === 'follower') {
      const lastSeenAt = this.ownerLastSeenAt.get(threadId) ?? 0
      if (Date.now() - lastSeenAt < OWNER_UNAVAILABLE_AFTER_MS) return 'follower'
      this.setRole(threadId, null)
    }
    const activeElection = this.elections.get(threadId)
    if (activeElection) return activeElection

    const actorId = this.actorId
    const version = this.lifecycleVersion
    let rejectDecision: (error: Error) => void = () => undefined
    let decide: (role: ChatThreadRole) => void = () => undefined
    const decision = new Promise<ChatThreadRole>((resolve, reject) => {
      decide = resolve
      rejectDecision = reject
    })
    this.elections.set(threadId, decision)

    let releaseLease: () => void = () => undefined
    const holdLease = new Promise<void>((resolve) => {
      releaseLease = resolve
    })
    const task = navigator.locks
      .request(
        `${OWNER_LOCK_PREFIX}:${actorId}:${threadId}`,
        { mode: 'exclusive', ifAvailable: true },
        async (lock) => {
          if (version !== this.lifecycleVersion || this.actorId !== actorId) {
            rejectDecision(new Error('Chat actor binding changed.'))
            return
          }
          if (!lock) {
            this.ownerLastSeenAt.set(threadId, Date.now())
            this.setRole(threadId, 'follower')
            decide('follower')
            return
          }
          this.setRole(threadId, 'owner')
          this.leases.set(threadId, { release: releaseLease, task: Promise.resolve() })
          this.post({ type: 'owner-available', threadId })
          this.rejectPendingRepliesForThread(
            threadId,
            'The previous thread owner stopped before answering the forwarded operation.'
          )
          decide('owner')
          await holdLease
        }
      )
      .then(() => undefined, (error: Error) => { rejectDecision(error) })
      .finally(() => {
        if (version !== this.lifecycleVersion) return
        const lease = this.leases.get(threadId)
        if (lease?.task === task) this.leases.delete(threadId)
        if (this.roles.get(threadId) === 'owner') this.setRole(threadId, null)
      })
    const lease = this.leases.get(threadId)
    if (lease) lease.task = task

    const role = await decision
    this.requireBinding(version)
    const acquiredLease = this.leases.get(threadId)
    if (acquiredLease) acquiredLease.task = task
    this.elections.delete(threadId)
    return role
  }

  async requestIntent<TResult>(threadId: string, intent: ChatThreadIntent): Promise<TResult> {
    const version = this.lifecycleVersion
    const role = await this.ensureThreadRole(threadId)
    this.requireBinding(version)
    if (role === 'owner') {
      if (!this.intentHandler) throw new Error('Thread owner intent handler is unavailable.')
      const result = await this.intentHandler(threadId, intent)
      this.requireBinding(version)
      return result as TResult
    }

    const intentId = crypto.randomUUID()
    const reply = new Promise<unknown>((resolve, reject) => {
      const timeoutId = setTimeout(() => {
        this.pendingReplies.delete(intentId)
        reject(
          new ThreadOwnerUnavailableError('Thread owner did not answer the forwarded operation.')
        )
      }, REPLY_TIMEOUT_MS)
      this.pendingReplies.set(intentId, { threadId, resolve, reject, timeoutId })
    })
    this.post({ type: 'intent', threadId, intentId, intent })
    try {
      const result = await reply
      this.requireBinding(version)
      return result as TResult
    } catch (error) {
      this.requireBinding(version)
      if (!(error instanceof ThreadOwnerUnavailableError)) throw error
      if (this.isOwner(threadId) && this.intentHandler) {
        const result = await this.intentHandler(threadId, intent)
        this.requireBinding(version)
        return result as TResult
      }
      this.setRole(threadId, null)
      const recoveredRole = await this.ensureThreadRole(threadId)
      this.requireBinding(version)
      if (recoveredRole !== 'owner' || !this.intentHandler) throw error
      const result = await this.intentHandler(threadId, intent)
      this.requireBinding(version)
      return result as TResult
    }
  }

  async withMessageSendLock<TResult>(
    threadId: string,
    messageId: string,
    action: () => Promise<TResult>
  ): Promise<TResult> {
    if (!this.actorId || !this.isOwner(threadId) || !navigator.locks) {
      throw new Error('Only the thread owner can send a queued follow-up.')
    }
    const version = this.lifecycleVersion
    return navigator.locks.request(
      `${SEND_LOCK_PREFIX}:${this.actorId}:${threadId}:${messageId}`,
      { mode: 'exclusive' },
      () => { this.requireBinding(version); return action() }
    )
  }

  publishThreadFrame(threadId: string, frame: unknown): void {
    if (!this.isOwner(threadId)) return
    this.post({ type: 'thread-frame', threadId, frame })
  }

  async requestThreadSnapshot<TSnapshot>(threadId: string, options: { forceReplay?: boolean } = {}): Promise<TSnapshot> {
    const version = this.lifecycleVersion
    const role = await this.ensureThreadRole(threadId)
    this.requireBinding(version)
    if (role === 'owner') {
      if (!this.snapshotProvider) throw new Error('Thread snapshot provider is unavailable.')
      const snapshot = await this.snapshotProvider(threadId, options.forceReplay)
      this.requireBinding(version)
      return snapshot as TSnapshot
    }
    const intentId = crypto.randomUUID()
    const reply = new Promise<unknown>((resolve, reject) => {
      const timeoutId = setTimeout(() => {
        this.pendingReplies.delete(intentId)
        reject(
          new ThreadOwnerUnavailableError('Thread owner did not provide a transcript snapshot.')
        )
      }, REPLY_TIMEOUT_MS)
      this.pendingReplies.set(intentId, { threadId, resolve, reject, timeoutId })
    })
    this.post({ type: 'snapshot-request', threadId, intentId, forceReplay: options.forceReplay })
    try {
      const snapshot = await reply
      this.requireBinding(version)
      return snapshot as TSnapshot
    } catch (error) {
      this.requireBinding(version)
      if (!(error instanceof ThreadOwnerUnavailableError)) throw error
      if (this.isOwner(threadId) && this.snapshotProvider) {
        const snapshot = await this.snapshotProvider(threadId, options.forceReplay)
        this.requireBinding(version)
        return snapshot as TSnapshot
      }
      this.setRole(threadId, null)
      const recoveredRole = await this.ensureThreadRole(threadId)
      this.requireBinding(version)
      if (recoveredRole !== 'owner' || !this.snapshotProvider) throw error
      const snapshot = await this.snapshotProvider(threadId, options.forceReplay)
      this.requireBinding(version)
      return snapshot as TSnapshot
    }
  }

  async releaseThread(threadId: string): Promise<void> {
    const version = this.lifecycleVersion
    const lease = this.leases.get(threadId)
    if (!lease) {
      this.setRole(threadId, null)
      return
    }
    this.leases.delete(threadId)
    this.setRole(threadId, null)
    lease.release()
    await lease.task
    if (version === this.lifecycleVersion) this.post({ type: 'owner-released', threadId })
  }

  dispose(): void {
    if (this.heartbeatTimer) clearInterval(this.heartbeatTimer)
    this.heartbeatTimer = null
    const channel = this.channel
    this.endBinding()
    this.channel = null
    this.actorId = null
    this.cleanupTask = this.releaseAllThreads().finally(() => channel?.close())
    this.ownerLastSeenAt.clear()
    this.frameListeners.clear()
    this.roleListeners.clear()
    this.intentHandler = null
    this.snapshotProvider = null
  }

  private endBinding(): number {
    this.lifecycleVersion += 1
    for (const pending of this.pendingReplies.values()) {
      clearTimeout(pending.timeoutId)
      pending.reject(new Error('Chat actor binding changed.'))
    }
    this.pendingReplies.clear()
    this.elections.clear()
    this.intentChains.clear()
    return this.lifecycleVersion
  }

  private requireBinding(version: number): void {
    if (version !== this.lifecycleVersion) throw new Error('Chat actor binding changed.')
  }

  private async releaseAllThreads(): Promise<void> {
    await Promise.all([...this.leases.keys()].map((threadId) => this.releaseThread(threadId)))
    this.roles.clear()
  }

  private setRole(threadId: string, role: ChatThreadRole | null): void {
    if (this.roles.get(threadId) === role || (!this.roles.has(threadId) && role === null)) return
    if (role) this.roles.set(threadId, role)
    else {
      this.roles.delete(threadId)
      this.ownerLastSeenAt.delete(threadId)
    }
    for (const listener of this.roleListeners) listener(threadId, role)
  }

  private post(
    envelope: Omit<CoordinationEnvelope, 'actorId' | 'senderId'> & {
      type: CoordinationEnvelope['type']
    }
  ): void {
    if (!this.actorId || !this.channel) return
    this.channel.postMessage({
      ...envelope,
      actorId: this.actorId,
      senderId: this.windowId,
    } satisfies CoordinationEnvelope)
  }

  private handleEnvelope(message: CoordinationEnvelope): void {
    if (!message || message.actorId !== this.actorId || message.senderId === this.windowId) {
      return
    }
    switch (message.type) {
      case 'owner-available':
      case 'owner-heartbeat':
        this.observeOwner(message.threadId)
        break
      case 'owner-released':
        this.handleOwnerReleased(message.threadId)
        break
      case 'thread-frame':
        this.handleThreadFrame(message)
        break
      case 'intent':
        this.handleIntent(message)
        break
      case 'snapshot-request':
        this.handleSnapshotRequest(message)
        break
      case 'intent-result':
      case 'snapshot-result':
        this.handleReply(message)
        break
    }
  }

  private observeOwner(threadId: string): void {
    if (this.isOwner(threadId)) return
    this.ownerLastSeenAt.set(threadId, Date.now())
    this.setRole(threadId, 'follower')
  }

  private handleOwnerReleased(threadId: string): void {
    if (this.isOwner(threadId)) return
    this.rejectPendingRepliesForThread(
      threadId,
      'Thread owner released the stream before answering the forwarded operation.'
    )
    this.setRole(threadId, null)
    void this.ensureThreadRole(threadId)
  }

  private handleThreadFrame(message: CoordinationEnvelope): void {
    if (this.isOwner(message.threadId)) return
    for (const listener of this.frameListeners) listener(message.threadId, message.frame)
  }

  private handleIntent(message: CoordinationEnvelope): void {
    if (!message.intentId || !message.intent || !this.isOwner(message.threadId)) return
    const handler = this.intentHandler
    if (!handler) return
    const version = this.lifecycleVersion
    const execute = async () => {
      if (version !== this.lifecycleVersion || !this.isOwner(message.threadId)) return
      try {
        const result = await handler(message.threadId, message.intent as ChatThreadIntent)
        if (version === this.lifecycleVersion) this.postIntentResult(message, { result })
      } catch (error) {
        if (version === this.lifecycleVersion) this.postIntentResult(message, {
          error: errorMessage(error),
          ...(error && typeof error === 'object' && 'code' in error && typeof error.code === 'string'
            ? { errorCode: error.code } : {}),
        })
      }
    }
    // History reads do not mutate the owner queue and must not hold up a
    // permission decision or other ordinary mutation from another window.
    if (CRITICAL_INTENT_KINDS.has(message.intent.kind) || message.intent.kind === 'history-page') {
      void execute()
      return
    }
    const previous = this.intentChains.get(message.threadId) ?? Promise.resolve()
    const next = previous.then(execute).finally(() => {
      if (this.intentChains.get(message.threadId) === next) {
        this.intentChains.delete(message.threadId)
      }
    })
    this.intentChains.set(message.threadId, next)
  }

  private postIntentResult(
    message: CoordinationEnvelope,
    outcome: { result?: unknown; error?: string; errorCode?: string }
  ): void {
    this.post({
      type: 'intent-result',
      threadId: message.threadId,
      intentId: message.intentId,
      targetId: message.senderId,
      ...outcome,
    })
  }

  private async handleSnapshotRequest(message: CoordinationEnvelope): Promise<void> {
    if (!message.intentId || !this.isOwner(message.threadId) || !this.snapshotProvider) return
    const version = this.lifecycleVersion
    try {
      const snapshot = await this.snapshotProvider(message.threadId, message.forceReplay)
      if (version === this.lifecycleVersion) this.postSnapshotResult(message, { snapshot })
    } catch (error) {
      if (version === this.lifecycleVersion) this.postSnapshotResult(message, { error: errorMessage(error) })
    }
  }

  private postSnapshotResult(
    message: CoordinationEnvelope,
    outcome: { snapshot?: unknown; error?: string }
  ): void {
    this.post({
      type: 'snapshot-result',
      threadId: message.threadId,
      intentId: message.intentId,
      targetId: message.senderId,
      ...outcome,
    })
  }

  private handleReply(message: CoordinationEnvelope): void {
    if (message.targetId !== this.windowId || !message.intentId) return
    const pending = this.pendingReplies.get(message.intentId)
    if (!pending) return
    this.pendingReplies.delete(message.intentId)
    clearTimeout(pending.timeoutId)
    if (message.error) {
      pending.reject(Object.assign(new Error(message.error),
        message.errorCode ? { code: message.errorCode } : {}))
      return
    }
    pending.resolve(message.type === 'snapshot-result' ? message.snapshot : message.result)
  }

  private rejectPendingRepliesForThread(threadId: string, message: string): void {
    for (const [intentId, pending] of this.pendingReplies) {
      if (pending.threadId !== threadId) continue
      this.pendingReplies.delete(intentId)
      clearTimeout(pending.timeoutId)
      pending.reject(new ThreadOwnerUnavailableError(message))
    }
  }

  private heartbeatAndRecoverUnavailableOwners(): void {
    if (!this.actorId || !this.channel) return
    const now = Date.now()
    for (const threadId of this.leases.keys()) {
      this.post({ type: 'owner-heartbeat', threadId })
    }
    for (const [threadId, role] of this.roles) {
      if (role !== 'follower') continue
      const lastSeenAt = this.ownerLastSeenAt.get(threadId) ?? 0
      if (now - lastSeenAt < OWNER_UNAVAILABLE_AFTER_MS || this.elections.has(threadId)) continue
      this.setRole(threadId, null)
      void this.ensureThreadRole(threadId)
    }
  }
}
