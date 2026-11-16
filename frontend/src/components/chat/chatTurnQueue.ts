import type { ChatMention } from '@/pages/ChatPage/mentions/types'
import type { ChatAttachmentReferenceModel } from '@/shared/api/generated/model'

/**
 * Explicit user request to run this turn as a Financial Mission.
 * `sourceId` is optional provenance from an authored
 * suggested task; a composer-armed mission carries the mode alone.
 */
export interface FinancialMissionIntent {
  mode: 'required'
  sourceId?: string
}

export interface ChatImageAttachment extends ChatAttachmentReferenceModel {
  /** Local-only preview; never persisted or sent to the backend. */
  previewUrl?: string
  detail: 'auto' | 'low' | 'high' | 'original'
}

export type ChatFileAttachment = ChatAttachmentReferenceModel

export interface ChatTurnSendPayload {
  query: string
  mentions: ChatMention[]
  images?: ChatImageAttachment[]
  files?: ChatFileAttachment[]
  financialMissionIntent?: FinancialMissionIntent
}

/** One user submission retained unchanged until its canonical user item commits. */
export interface ChatTurnSubmission {
  clientUserMessageId: string
  query: string
  mentions: ChatMention[]
  images?: ChatImageAttachment[]
  files?: ChatFileAttachment[]
  model: string
  effort: string
  currentRoute?: string | null
  financialMissionIntent?: FinancialMissionIntent
  createdAt?: number
}

export type ChatQueueDelivery = 'queued' | 'pendingStart' | 'pendingSteer' | 'acceptedSteer'
export type ChatQueuePausedReason = 'interrupted' | 'sendFailed' | 'awaitingReceipt'
export type ChatQueueingPreference = 'queue' | 'steer'

export interface ChatTurnQueueItem {
  submission: ChatTurnSubmission
  delivery: ChatQueueDelivery
  pausedReason: ChatQueuePausedReason | null
}

export interface ChatTurnQueueSnapshot {
  activeTurnId: string | null
  startPending: boolean
  pendingSteers: number
  queuedMessages: number
  interruptPending: boolean
  queueingPreference: ChatQueueingPreference
  pausedReason: ChatQueuePausedReason | null
  supported: boolean
  unsupportedReason: string | null
  items: readonly ChatTurnQueueItem[]
}

export type ChatSubmissionRoute =
  | { kind: 'start'; submission: ChatTurnSubmission }
  | { kind: 'steer'; submission: ChatTurnSubmission; turnId: string }
  | { kind: 'queued'; submission: ChatTurnSubmission }

export interface ChatTurnSettlement {
  next: ChatTurnSubmission | null
}

interface ThreadQueueState {
  activeTurnId: string | null
  startPending: ChatTurnSubmission | null
  items: ChatTurnQueueItem[]
  interruptPending: boolean
  pausedReason: ChatQueuePausedReason | null
}

interface PersistedThreadQueue {
  startPending: ChatTurnSubmission | null
  items: ChatTurnQueueItem[]
  pausedReason: ChatQueuePausedReason | null
}

interface PersistedActorQueue {
  revision: number
  queueingPreference: ChatQueueingPreference
  threads: Record<string, PersistedThreadQueue>
}

interface QueueBroadcastMessage {
  type: 'snapshot'
  actorId: string
  writerId: string
  state: PersistedActorQueue
}

const DATABASE_NAME = 'vestry-chat-queued-follow-ups'
const DATABASE_STORE = 'actors'
const DATABASE_VERSION = 2
const CHANNEL_PREFIX = 'vestry-chat-queued-follow-ups'
const LOCK_PREFIX = 'vestry-chat-queued-follow-ups-mutation'
const PERSIST_LOCK_PREFIX = 'vestry-chat-queued-follow-ups-state'

const emptyThreadQueue = (): ThreadQueueState => ({
  activeTurnId: null,
  startPending: null,
  items: [],
  interruptPending: false,
  pausedReason: null,
})

const copySubmission = (submission: ChatTurnSubmission): ChatTurnSubmission => ({
  ...submission,
  mentions: submission.mentions.map((mention) => ({ ...mention })),
  ...(submission.images
    ? {
        images: submission.images.map(({ previewUrl: localPreviewUrl, ...image }) => {
          void localPreviewUrl
          return { ...image }
        }),
      }
    : {}),
  ...(submission.files ? { files: submission.files.map((file) => ({ ...file })) } : {}),
  createdAt: submission.createdAt ?? Date.now(),
})

const copyItem = (item: ChatTurnQueueItem): ChatTurnQueueItem => ({
  delivery: item.delivery,
  pausedReason: item.pausedReason,
  submission: copySubmission(item.submission),
})

const openQueueDatabase = (factory: IDBFactory): Promise<IDBDatabase> =>
  new Promise((resolve, reject) => {
    const request = factory.open(DATABASE_NAME, DATABASE_VERSION)
    request.onupgradeneeded = () => {
      if (request.result.objectStoreNames.contains(DATABASE_STORE)) {
        request.result.deleteObjectStore(DATABASE_STORE)
      }
      request.result.createObjectStore(DATABASE_STORE)
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error ?? new Error('Unable to open queued messages'))
  })

const readActorQueue = async (
  factory: IDBFactory,
  actorId: string
): Promise<PersistedActorQueue | null> => {
  const database = await openQueueDatabase(factory)
  try {
    return await new Promise((resolve, reject) => {
      const request = database
        .transaction(DATABASE_STORE, 'readonly')
        .objectStore(DATABASE_STORE)
        .get(actorId)
      request.onsuccess = () => resolve((request.result as PersistedActorQueue | undefined) ?? null)
      request.onerror = () =>
        reject(request.error ?? new Error('Unable to restore queued messages'))
    })
  } finally {
    database.close()
  }
}

const writeActorQueue = async (
  factory: IDBFactory,
  actorId: string,
  state: PersistedActorQueue
): Promise<void> => {
  const database = await openQueueDatabase(factory)
  try {
    await new Promise<void>((resolve, reject) => {
      const transaction = database.transaction(DATABASE_STORE, 'readwrite')
      transaction.objectStore(DATABASE_STORE).put(state, actorId)
      transaction.oncomplete = () => resolve()
      transaction.onerror = () =>
        reject(transaction.error ?? new Error('Unable to persist queued messages'))
      transaction.onabort = () =>
        reject(transaction.error ?? new Error('Queued message persistence aborted'))
    })
  } finally {
    database.close()
  }
}

/**
 * The single app-global queued-follow-ups store.
 *
 * IndexedDB owns refresh persistence, BroadcastChannel owns revisioned window
 * convergence, and Web Locks serializes every transport-producing mutation.
 * There is deliberately no localStorage or in-memory compatibility fallback.
 */
export class QueuedFollowUpsStore {
  private readonly threads = new Map<string, ThreadQueueState>()
  private readonly snapshots = new Map<string, ChatTurnQueueSnapshot>()
  private readonly listeners = new Set<() => void>()
  private readonly writerId = crypto.randomUUID()
  private actorId: string | null = null
  private databaseFactory: IDBFactory | null = null
  private revision = 0
  private queueingPreference: ChatQueueingPreference = 'queue'
  private channel: BroadcastChannel | null = null
  private supported = true
  private unsupportedReason: string | null = null
  private persistChain: Promise<void> = Promise.resolve()
  private mutationVersion = 0
  private preferenceMutationVersion = 0
  private readonly threadMutationVersions = new Map<string, number>()

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  async bindActor(actorId: string | null): Promise<void> {
    if (actorId === this.actorId) return
    this.channel?.close()
    this.channel = null
    this.actorId = actorId
    this.databaseFactory = typeof indexedDB === 'undefined' ? null : indexedDB
    this.revision = 0
    this.queueingPreference = 'queue'
    this.mutationVersion = 0
    this.preferenceMutationVersion = 0
    this.threadMutationVersions.clear()
    this.threads.clear()
    this.snapshots.clear()
    this.supported = true
    this.unsupportedReason = null

    if (!actorId) {
      this.emit()
      return
    }
    if (
      typeof indexedDB === 'undefined' ||
      typeof BroadcastChannel === 'undefined' ||
      typeof navigator === 'undefined' ||
      !navigator.locks
    ) {
      this.supported = false
      this.unsupportedReason =
        'Queued messages require IndexedDB, BroadcastChannel, and Web Locks in this browser.'
      this.emit()
      return
    }

    try {
      await navigator.locks.request(`${LOCK_PREFIX}:${actorId}`, async () => {
        const persisted = await readActorQueue(indexedDB, actorId)
        if (this.actorId === actorId && persisted) this.applyPersisted(persisted)
      })
      if (this.actorId !== actorId) return
      this.channel = new BroadcastChannel(`${CHANNEL_PREFIX}:${actorId}`)
    } catch (error) {
      this.supported = false
      this.unsupportedReason =
        error instanceof Error ? error.message : 'Queued message persistence is unavailable.'
      this.emit()
      return
    }
    this.channel.onmessage = (event: MessageEvent<QueueBroadcastMessage>) => {
      const message = event.data
      if (
        message?.type !== 'snapshot' ||
        message.actorId !== this.actorId ||
        message.writerId === this.writerId ||
        message.state.revision <= this.revision
      ) {
        return
      }
      this.applyPersisted(message.state, true)
      this.emit()
    }
    this.emit()
  }

  dispose(): void {
    this.actorId = null
    this.channel?.close()
    this.channel = null
    this.listeners.clear()
  }

  private state(threadId: string): ThreadQueueState {
    let state = this.threads.get(threadId)
    if (!state) {
      state = emptyThreadQueue()
      this.threads.set(threadId, state)
    }
    return state
  }

  private emit(threadId?: string): void {
    if (threadId) this.snapshots.delete(threadId)
    else this.snapshots.clear()
    for (const listener of this.listeners) listener()
  }

  private persisted(): PersistedActorQueue {
    return {
      revision: this.revision,
      queueingPreference: this.queueingPreference,
      threads: Object.fromEntries(
        [...this.threads.entries()]
          .filter(([, state]) => state.startPending || state.items.length > 0)
          .map(([threadId, state]) => [
            threadId,
            {
              startPending: state.startPending ? copySubmission(state.startPending) : null,
              items: state.items.map(copyItem),
              pausedReason: state.pausedReason,
            },
          ])
      ),
    }
  }

  private applyPersisted(persisted: PersistedActorQueue, preserveDirty = false): void {
    this.revision = persisted.revision
    if (!preserveDirty || this.preferenceMutationVersion === 0) {
      this.queueingPreference = persisted.queueingPreference
    }
    const localThreads = new Map(this.threads)
    const runtime = this.captureRuntimeState()
    this.threads.clear()
    for (const [threadId, saved] of Object.entries(persisted.threads)) {
      this.restorePersistedThread(threadId, saved, localThreads, runtime, preserveDirty)
    }
    if (preserveDirty) {
      for (const threadId of this.threadMutationVersions.keys()) {
        const local = localThreads.get(threadId)
        if (local) this.threads.set(threadId, local)
      }
    }
    for (const [threadId, live] of runtime) {
      if (this.threads.has(threadId) || (!live.activeTurnId && !live.interruptPending)) continue
      this.threads.set(threadId, { ...emptyThreadQueue(), ...live })
    }
  }

  private captureRuntimeState(): Map<
    string,
    Pick<ThreadQueueState, 'activeTurnId' | 'interruptPending'>
  > {
    return new Map(
      [...this.threads.entries()].map(([threadId, state]) => [
        threadId,
        { activeTurnId: state.activeTurnId, interruptPending: state.interruptPending },
      ])
    )
  }

  private restorePersistedThread(
    threadId: string,
    saved: PersistedThreadQueue,
    localThreads: ReadonlyMap<string, ThreadQueueState>,
    runtime: ReadonlyMap<string, Pick<ThreadQueueState, 'activeTurnId' | 'interruptPending'>>,
    preserveDirty: boolean
  ): void {
    const local = localThreads.get(threadId)
    if (preserveDirty && this.threadMutationVersions.has(threadId) && local) {
      this.threads.set(threadId, local)
      return
    }
    const live = runtime.get(threadId)
    this.threads.set(threadId, {
      activeTurnId: live?.activeTurnId ?? null,
      interruptPending: live?.interruptPending ?? false,
      startPending: saved.startPending ? copySubmission(saved.startPending) : null,
      items: saved.items.map(copyItem),
      pausedReason: saved.pausedReason,
    })
  }

  private changed(threadId?: string, replaceAll = false): void {
    const mutationVersion = ++this.mutationVersion
    if (threadId) this.threadMutationVersions.set(threadId, mutationVersion)
    else this.preferenceMutationVersion = mutationVersion
    const localThread = threadId ? (this.persisted().threads[threadId] ?? null) : null
    const localQueueingPreference = this.queueingPreference
    const replacement = replaceAll ? this.persisted() : null
    this.emit(threadId)
    if (!this.actorId || !this.supported) return
    const actorId = this.actorId
    const factory = this.databaseFactory
    if (!factory) return
    this.persistChain = this.persistChain
      .then(() =>
        this.persistMutation({
          actorId,
          factory,
          localQueueingPreference,
          localThread,
          replaceAll,
          replacement,
          threadId,
        })
      )
      .then((snapshot) => {
        if (threadId && this.threadMutationVersions.get(threadId) === mutationVersion) {
          this.threadMutationVersions.delete(threadId)
        }
        if (!threadId && this.preferenceMutationVersion === mutationVersion) {
          this.preferenceMutationVersion = 0
        }
        if (this.actorId !== actorId) return
        this.applyPersisted(snapshot, true)
        this.channel?.postMessage({
          type: 'snapshot',
          actorId,
          writerId: this.writerId,
          state: snapshot,
        } satisfies QueueBroadcastMessage)
      })
      .catch((error) => {
        this.supported = false
        this.unsupportedReason =
          error instanceof Error ? error.message : 'Queued message persistence failed.'
        this.emit()
      })
  }

  private async persistMutation(options: {
    actorId: string
    factory: IDBFactory
    localQueueingPreference: ChatQueueingPreference
    localThread: PersistedThreadQueue | null
    replaceAll: boolean
    replacement: PersistedActorQueue | null
    threadId?: string
  }): Promise<PersistedActorQueue> {
    const {
      actorId,
      factory,
      localQueueingPreference,
      localThread,
      replaceAll,
      replacement,
      threadId,
    } = options
    return navigator.locks.request(`${PERSIST_LOCK_PREFIX}:${actorId}`, async () => {
      const persisted = (await readActorQueue(factory, actorId)) ?? {
        revision: 0,
        queueingPreference: 'queue',
        threads: {},
      }
      const threads = replaceAll ? { ...(replacement?.threads ?? {}) } : { ...persisted.threads }
      if (!replaceAll && threadId) {
        if (localThread) threads[threadId] = localThread
        else delete threads[threadId]
      }
      const queueingPreference = replaceAll
        ? (replacement?.queueingPreference ?? localQueueingPreference)
        : threadId
          ? persisted.queueingPreference
          : localQueueingPreference
      const next: PersistedActorQueue = {
        revision: Math.max(persisted.revision + 1, Date.now()),
        queueingPreference,
        threads,
      }
      await writeActorQueue(factory, actorId, next)
      return next
    })
  }

  private async refreshPersisted(): Promise<void> {
    if (!this.actorId || !this.supported || !this.databaseFactory) return
    const persisted = await readActorQueue(this.databaseFactory, this.actorId)
    if (persisted && persisted.revision > this.revision) this.applyPersisted(persisted, true)
  }

  async withTransportLock<T>(threadId: string, action: () => Promise<T> | T): Promise<T | null> {
    if (!this.actorId) throw new Error('Queued messages are not bound to an authenticated actor.')
    if (!this.supported || typeof navigator === 'undefined' || !navigator.locks) {
      throw new Error(this.unsupportedReason ?? 'Queued message coordination is unavailable.')
    }
    try {
      // Finish this window's preceding durable mutation before joining the
      // cross-window lock. Never hold the Web Lock while IndexedDB is writing:
      // a later critical turn request must be able to claim immediately.
      await this.persistChain
      let ownPersistence = Promise.resolve()
      const result = await navigator.locks.request(
        `${LOCK_PREFIX}:${this.actorId}:${threadId}`,
        async () => {
          await this.refreshPersisted()
          const result = await action()
          ownPersistence = this.persistChain
          return result
        }
      )
      await ownPersistence
      return result
    } catch (error) {
      this.supported = false
      this.unsupportedReason =
        error instanceof Error ? error.message : 'Queued message coordination failed.'
      this.emit()
      throw error
    }
  }

  private async runCriticalTransportMutation<T>(action: () => Promise<T> | T): Promise<T | null> {
    if (!this.actorId) throw new Error('Queued messages are not bound to an authenticated actor.')
    if (!this.supported || typeof navigator === 'undefined' || !navigator.locks) {
      throw new Error(this.unsupportedReason ?? 'Queued message coordination is unavailable.')
    }
    try {
      // Codex dispatches turn/start and turn/steer as critical work. The
      // per-thread Web-Lock lease in ChatWindowCoordinator already elects one
      // mutation/transport owner, and the claim below is synchronous in that
      // owner. A second queue lock would let an ordinary IndexedDB refresh
      // delay the critical request, so persistence is appended by changed()
      // only after this in-memory claim returns.
      return await action()
    } catch (error) {
      this.supported = false
      this.unsupportedReason =
        error instanceof Error ? error.message : 'Queued message coordination failed.'
      this.emit()
      throw error
    }
  }

  setQueueingPreference(_threadId: string, preference: ChatQueueingPreference): void {
    if (this.queueingPreference === preference) return
    this.queueingPreference = preference
    this.changed()
  }

  async setQueueingPreferenceForMutation(
    threadId: string,
    preference: ChatQueueingPreference
  ): Promise<void> {
    await this.withTransportLock(threadId, () => this.setQueueingPreference(threadId, preference))
  }

  route(threadId: string, original: ChatTurnSubmission): ChatSubmissionRoute {
    const submission = copySubmission(original)
    const state = this.state(threadId)
    if (state.activeTurnId) {
      if (this.queueingPreference === 'steer') {
        state.items.push({ submission, delivery: 'pendingSteer', pausedReason: null })
        this.changed(threadId)
        return { kind: 'steer', submission, turnId: state.activeTurnId }
      }
      state.items.push({ submission, delivery: 'queued', pausedReason: null })
      this.changed(threadId)
      return { kind: 'queued', submission }
    }
    if (state.startPending) {
      state.items.push({ submission, delivery: 'queued', pausedReason: null })
      this.changed(threadId)
      return { kind: 'queued', submission }
    }
    state.startPending = submission
    this.changed(threadId)
    return { kind: 'start', submission }
  }

  async routeForTransport(
    threadId: string,
    submission: ChatTurnSubmission
  ): Promise<ChatSubmissionRoute | null> {
    return this.runCriticalTransportMutation(() => this.route(threadId, submission))
  }

  claimQueuedSteer(
    threadId: string,
    clientUserMessageId: string
  ): Extract<ChatSubmissionRoute, { kind: 'steer' }> | null {
    const state = this.state(threadId)
    if (!state.activeTurnId || state.pausedReason === 'interrupted' || state.pausedReason === 'awaitingReceipt') return null
    const item = state.items.find(
      (candidate) => candidate.submission.clientUserMessageId === clientUserMessageId
    )
    if (!item || item.delivery === 'pendingSteer') return null
    item.delivery = 'pendingSteer'
    item.pausedReason = null
    if (state.pausedReason === 'sendFailed') state.pausedReason = null
    this.changed(threadId)
    return { kind: 'steer', submission: item.submission, turnId: state.activeTurnId }
  }

  async claimQueuedSteerForTransport(
    threadId: string,
    clientUserMessageId: string
  ): Promise<Extract<ChatSubmissionRoute, { kind: 'steer' }> | null> {
    return this.runCriticalTransportMutation(() =>
      this.claimQueuedSteer(threadId, clientUserMessageId)
    )
  }

  retry(threadId: string, clientUserMessageId: string): ChatSubmissionRoute | null {
    const state = this.state(threadId)
    if (state.pausedReason === 'awaitingReceipt') return null
    const item = state.items.find(
      (candidate) => candidate.submission.clientUserMessageId === clientUserMessageId
    )
    if (!item || item.pausedReason !== 'sendFailed') return null
    item.submission = { ...item.submission, clientUserMessageId: crypto.randomUUID() }
    item.pausedReason = null
    state.pausedReason = null
    if (state.activeTurnId) {
      item.delivery = 'pendingSteer'
      this.changed(threadId)
      return { kind: 'steer', submission: item.submission, turnId: state.activeTurnId }
    }
    item.delivery = 'pendingStart'
    state.startPending = item.submission
    this.changed(threadId)
    return { kind: 'start', submission: item.submission }
  }

  async retryForTransport(
    threadId: string,
    clientUserMessageId: string
  ): Promise<ChatSubmissionRoute | null> {
    return this.runCriticalTransportMutation(() => this.retry(threadId, clientUserMessageId))
  }

  takeQueued(threadId: string, clientUserMessageId: string): ChatTurnSubmission | null {
    const state = this.state(threadId)
    const index = state.items.findIndex(
      (item) => item.submission.clientUserMessageId === clientUserMessageId
    )
    if (index < 0) return null
    if (state.items[index]?.pausedReason === 'awaitingReceipt') return null
    const [item] = state.items.splice(index, 1)
    if (state.items.length === 0 ||
      (state.pausedReason !== null && !state.items.some((candidate) => candidate.pausedReason === state.pausedReason))) {
      state.pausedReason = null
    }
    this.changed(threadId)
    return item?.submission ?? null
  }

  async deleteForTransport(
    threadId: string,
    clientUserMessageId: string,
    beforeRemove?: (submission: ChatTurnSubmission) => Promise<void>
  ): Promise<{ removed: ChatTurnSubmission; next: ChatTurnSubmission | null } | null> {
    return this.withTransportLock(threadId, async () => {
      const candidate = this.state(threadId).items.find(
        (item) => item.submission.clientUserMessageId === clientUserMessageId
      )
      if (!candidate) return null
      await beforeRemove?.(candidate.submission)
      const removed = this.takeQueued(threadId, clientUserMessageId)
      if (!removed) return null
      const state = this.state(threadId)
      if (
        state.activeTurnId ||
        state.startPending ||
        state.pausedReason ||
        state.items.length === 0
      ) {
        return { removed, next: null }
      }
      const next = state.items[0]
      if (!next) return { removed, next: null }
      next.delivery = 'pendingStart'
      state.startPending = next.submission
      this.changed(threadId)
      return { removed, next: next.submission }
    })
  }

  async removeQueuedForMutation(
    threadId: string,
    clientUserMessageId: string
  ): Promise<{ index: number; submission: ChatTurnSubmission } | null> {
    return this.withTransportLock(threadId, () => {
      const index = this.state(threadId).items.findIndex(
        (item) => item.submission.clientUserMessageId === clientUserMessageId
      )
      if (index < 0) return null
      const submission = this.takeQueued(threadId, clientUserMessageId)
      return submission ? { index, submission } : null
    })
  }

  restoreQueued(
    threadId: string,
    index: number,
    submission: ChatTurnSubmission,
    pausedReason: ChatQueuePausedReason | null = null
  ): void {
    const state = this.state(threadId)
    if (
      state.items.some(
        (item) => item.submission.clientUserMessageId === submission.clientUserMessageId
      )
    )
      return
    state.items.splice(Math.min(Math.max(index, 0), state.items.length), 0, {
      submission: copySubmission(submission),
      delivery: 'queued',
      pausedReason,
    })
    if (pausedReason && state.pausedReason !== 'awaitingReceipt') state.pausedReason = pausedReason
    this.changed(threadId)
  }

  async restoreQueuedForMutation(
    threadId: string,
    index: number,
    submission: ChatTurnSubmission,
    pausedReason: ChatQueuePausedReason | null = null
  ): Promise<void> {
    await this.withTransportLock(threadId, () =>
      this.restoreQueued(threadId, index, submission, pausedReason)
    )
  }

  /** Retain one uncertain admission in the existing replay/retry owner. */
  async retainUnconfirmedSubmission(
    actorId: string,
    threadId: string,
    submission: ChatTurnSubmission
  ): Promise<void> {
    if (this.actorId !== actorId) throw new Error('Chat account changed during submission.')
    await this.withTransportLock(threadId, () => {
      if (this.actorId !== actorId) throw new Error('Chat account changed during submission.')
      const state = this.state(threadId)
      if (state.startPending?.clientUserMessageId !== submission.clientUserMessageId && !state.items.some((item) => item.submission.clientUserMessageId === submission.clientUserMessageId)) {
        const retained = copySubmission(submission)
        state.items.push({ submission: retained, delivery: 'pendingStart', pausedReason: 'awaitingReceipt' })
        if (!state.startPending) state.startPending = retained
      }
      this.markSubmissionUncertain(threadId, submission.clientUserMessageId)
    })
  }

  markSubmissionUncertain(threadId: string, clientUserMessageId: string): boolean {
    const state = this.state(threadId)
    const existing = state.items.find((item) => item.submission.clientUserMessageId === clientUserMessageId)
    const submission = existing?.submission ?? (state.startPending?.clientUserMessageId === clientUserMessageId ? state.startPending : null)
    if (!submission) return false // Canonical input already consumed this receipt.
    if (existing) existing.pausedReason = 'awaitingReceipt'
    else state.items.push({ submission: copySubmission(submission), delivery: 'pendingStart', pausedReason: 'awaitingReceipt' })
    state.pausedReason = 'awaitingReceipt'
    this.changed(threadId)
    return true
  }

  acknowledgeInputReceipt(threadId: string, clientUserMessageId: string): void {
    const state = this.state(threadId)
    const pending = state.startPending?.clientUserMessageId === clientUserMessageId
    const remaining = state.items.filter((item) => item.submission.clientUserMessageId !== clientUserMessageId)
    if (!pending && remaining.length === state.items.length) return
    if (pending) state.startPending = null
    state.items = remaining
    if (state.pausedReason && !remaining.some((item) => item.pausedReason === state.pausedReason)) state.pausedReason = null
    // A replayed receipt can refer to an old terminal turn; it does not establish
    // which turn is active now. The canonical transcript owns that state.
    this.changed(threadId)
  }

  reorder(threadId: string, orderedIds: readonly string[]): void {
    const state = this.state(threadId)
    if (state.items.length <= 1) return
    const byId = new Map(state.items.map((item) => [item.submission.clientUserMessageId, item]))
    const ordered = orderedIds.flatMap((id) => {
      const item = byId.get(id)
      if (!item) return []
      byId.delete(id)
      return [item]
    })
    state.items = [...ordered, ...byId.values()]
    this.changed(threadId)
  }

  async reorderForMutation(threadId: string, orderedIds: readonly string[]): Promise<void> {
    await this.withTransportLock(threadId, () => this.reorder(threadId, orderedIds))
  }

  observeTurnStarted(threadId: string, turnId: string, clientUserMessageId?: string | null): void {
    const state = this.state(threadId)
    const activeChanged = state.activeTurnId !== turnId
    state.activeTurnId = turnId
    let durableChanged = false
    if (clientUserMessageId && state.startPending?.clientUserMessageId === clientUserMessageId) {
      state.startPending = null
      durableChanged = true
    }
    if (clientUserMessageId) {
      const index = state.items.findIndex(
        (item) => item.submission.clientUserMessageId === clientUserMessageId
      )
      const item = index >= 0 ? state.items[index] : undefined
      if (item?.delivery === 'pendingStart') {
        state.items.splice(index, 1)
        durableChanged = true
      } else if (item?.delivery === 'pendingSteer') {
        // A replayed/live user item proves the steer reached the server, so it
        // must not be sent again. Keep its restore payload until item/completed.
        item.delivery = 'acceptedSteer'
        item.pausedReason = null
        durableChanged = true
      }
    }
    const pauseCleared = state.pausedReason !== null && (state.items.length === 0 ||
      (state.pausedReason === 'awaitingReceipt' && !state.items.some((item) => item.pausedReason === 'awaitingReceipt')))
    if (pauseCleared) {
      state.pausedReason = null
      if (state.startPending) durableChanged = true
    }
    if (durableChanged) this.changed(threadId)
    else if (activeChanged || pauseCleared) this.emit(threadId)
  }

  resolveStart(threadId: string, submission: ChatTurnSubmission, turnId: string): void {
    const state = this.state(threadId)
    // Admission only binds an outstanding claim. Canonical commitment or a
    // terminal may have consumed it before this RPC continuation runs.
    if (state.startPending?.clientUserMessageId !== submission.clientUserMessageId) return
    if (state.activeTurnId) return
    state.activeTurnId = turnId
    this.emit(threadId)
  }

  rejectStart(threadId: string, clientUserMessageId: string): ChatTurnSubmission | null {
    const state = this.state(threadId)
    let submission: ChatTurnSubmission | null = null
    if (state.startPending?.clientUserMessageId === clientUserMessageId) {
      submission = state.startPending
      state.startPending = null
    } else {
      const item = state.items.find(
        (candidate) => candidate.submission.clientUserMessageId === clientUserMessageId
      )
      if (item) submission = item.submission
    }
    if (!submission) return null
    const existing = state.items.find(
      (item) => item.submission.clientUserMessageId === clientUserMessageId
    )
    if (existing) {
      existing.delivery = 'queued'
      existing.pausedReason = 'sendFailed'
    } else {
      state.items.unshift({ submission, delivery: 'queued', pausedReason: 'sendFailed' })
    }
    state.pausedReason = state.items.some((item) => item.pausedReason === 'awaitingReceipt') ? 'awaitingReceipt' : 'sendFailed'
    this.changed(threadId)
    return submission
  }

  rejectSteer(threadId: string, clientUserMessageId: string): boolean {
    const state = this.state(threadId)
    const item = state.items.find(
      (candidate) => candidate.submission.clientUserMessageId === clientUserMessageId
    )
    if (!item || item.delivery !== 'pendingSteer') return false
    item.delivery = 'queued'
    item.pausedReason = 'sendFailed'
    state.pausedReason = state.items.some((item) => item.pausedReason === 'awaitingReceipt') ? 'awaitingReceipt' : 'sendFailed'
    this.changed(threadId)
    return true
  }

  rerouteSteerAsStart(threadId: string, clientUserMessageId: string): ChatTurnSubmission | null {
    const state = this.state(threadId)
    const item = state.items.find(
      (candidate) => candidate.submission.clientUserMessageId === clientUserMessageId
    )
    if (!item || item.delivery !== 'pendingSteer') return null
    state.activeTurnId = null
    state.interruptPending = false
    state.pausedReason = null
    item.delivery = 'pendingStart'
    item.pausedReason = null
    state.startPending = item.submission
    this.changed(threadId)
    return item.submission
  }

  rebindPendingSteer(
    threadId: string,
    clientUserMessageId: string,
    actualTurnId: string
  ): Extract<ChatSubmissionRoute, { kind: 'steer' }> | null {
    const state = this.state(threadId)
    const item = state.items.find(
      (candidate) => candidate.submission.clientUserMessageId === clientUserMessageId
    )
    if (!item || item.delivery !== 'pendingSteer' || !actualTurnId) return null
    state.activeTurnId = actualTurnId
    this.emit(threadId)
    return { kind: 'steer', submission: item.submission, turnId: actualTurnId }
  }

  /**
   * Codex removes a queued row as soon as turn/steer is accepted, while
   * retaining the original message until the canonical user item commits.
   * Keep that recovery payload in the one durable QueueStore, but exclude it
   * from the visible queued-message projection.
   */
  resolveSteer(threadId: string, clientUserMessageId: string): boolean {
    const state = this.state(threadId)
    const item = state.items.find(
      (candidate) => candidate.submission.clientUserMessageId === clientUserMessageId
    )
    if (!item || item.delivery !== 'pendingSteer') return false
    item.delivery = 'acceptedSteer'
    item.pausedReason = null
    this.changed(threadId)
    return true
  }

  commitSteer(threadId: string, clientUserMessageId: string | null): ChatTurnSubmission | null {
    if (!clientUserMessageId) return null
    const state = this.state(threadId)
    const index = state.items.findIndex(
      (item) =>
        (item.delivery === 'pendingSteer' || item.delivery === 'acceptedSteer') &&
        item.submission.clientUserMessageId === clientUserMessageId
    )
    if (index < 0) return null
    const [committed] = state.items.splice(index, 1)
    if (state.items.length === 0 || (state.pausedReason === 'awaitingReceipt' && !state.items.some((item) => item.pausedReason === 'awaitingReceipt'))) state.pausedReason = null
    this.changed(threadId)
    return committed?.submission ?? null
  }

  beginInterrupt(threadId: string): string | null {
    const state = this.state(threadId)
    if (state.interruptPending) return null
    state.interruptPending = true
    this.emit(threadId)
    return state.activeTurnId
  }

  endInterruptRequest(threadId: string): void {
    const state = this.state(threadId)
    if (!state.interruptPending) return
    state.interruptPending = false
    this.emit(threadId)
  }

  settle(
    threadId: string,
    turnId: string,
    outcome: 'completed' | 'interrupted' | 'failed'
  ): ChatTurnSettlement {
    const state = this.state(threadId)
    if (state.activeTurnId && turnId && state.activeTurnId !== turnId) return { next: null }
    if (state.pausedReason === 'awaitingReceipt') {
      // A terminal without this input's canonical client id is not its receipt.
      state.activeTurnId = null
      state.interruptPending = false
      this.emit(threadId)
      return { next: null }
    }
    if (outcome === 'completed' && this.hasClaimedNext(state)) {
      state.activeTurnId = null
      state.interruptPending = false
      this.emit(threadId)
      return { next: null }
    }
    state.activeTurnId = null
    state.interruptPending = false

    if (outcome === 'interrupted') {
      return this.settleInterrupted(threadId, state)
    }
    if (outcome === 'failed') {
      return this.settleFailed(threadId, state)
    }
    return this.settleCompleted(threadId, state)
  }

  private hasClaimedNext(state: ThreadQueueState): boolean {
    const pendingId = state.startPending?.clientUserMessageId
    return Boolean(
      pendingId &&
        state.items.some(
          (item) =>
            item.delivery === 'pendingStart' && item.submission.clientUserMessageId === pendingId
        )
    )
  }

  private settleInterrupted(threadId: string, state: ThreadQueueState): ChatTurnSettlement {
    const pending = state.startPending
    if (
      pending &&
      !state.items.some(
        (item) => item.submission.clientUserMessageId === pending.clientUserMessageId
      )
    ) {
      state.items.unshift({
        submission: pending,
        delivery: 'queued',
        pausedReason: 'interrupted',
      })
    }
    state.startPending = null
    state.pausedReason = 'interrupted'
    state.items = state.items.map((item) => ({
      ...item,
      delivery: 'queued',
      pausedReason: 'interrupted',
    }))
    // With no queued payload, the canonical terminal owns the pause state.
    if (pending || state.items.length > 0) this.changed(threadId)
    else this.emit(threadId)
    return { next: null }
  }

  private settleFailed(threadId: string, state: ThreadQueueState): ChatTurnSettlement {
    const hadPending = state.startPending !== null
    if (state.startPending) {
      const pending = state.startPending
      const existing = state.items.find(
        (item) => item.submission.clientUserMessageId === pending.clientUserMessageId
      )
      if (existing) {
        existing.delivery = 'queued'
        existing.pausedReason = 'sendFailed'
      } else {
        state.items.unshift({
          submission: pending,
          delivery: 'queued',
          pausedReason: 'sendFailed',
        })
      }
      state.startPending = null
    }
    state.items = state.items.map((item) =>
      item.delivery === 'pendingSteer' || item.delivery === 'acceptedSteer'
        ? { ...item, delivery: 'queued', pausedReason: 'sendFailed' }
        : item
    )
    if (state.items.length > 0 && !state.items.some((item) => item.pausedReason === 'sendFailed')) {
      const first = state.items[0]
      if (first) first.pausedReason = 'sendFailed'
    }
    state.pausedReason = state.items.length > 0 ? 'sendFailed' : null
    if (hadPending || state.items.length > 0) this.changed(threadId)
    else this.emit(threadId)
    return { next: null }
  }

  private settleCompleted(threadId: string, state: ThreadQueueState): ChatTurnSettlement {
    const hadPending = state.startPending !== null
    state.startPending = null
    const uncommittedSteer = state.items.find(
      (item) => item.delivery === 'pendingSteer' || item.delivery === 'acceptedSteer'
    )
    if (uncommittedSteer) {
      uncommittedSteer.delivery = 'queued'
      uncommittedSteer.pausedReason = 'sendFailed'
      state.pausedReason = 'sendFailed'
      this.changed(threadId)
      return { next: null }
    }
    if (state.pausedReason || state.items.length === 0) {
      if (hadPending) this.changed(threadId)
      else this.emit(threadId)
      return { next: null }
    }
    const next = state.items[0]
    if (!next) return { next: null }
    next.delivery = 'pendingStart'
    state.startPending = next.submission
    this.changed(threadId)
    return { next: next.submission }
  }

  async settleForTransport(
    threadId: string,
    turnId: string,
    outcome: 'completed' | 'interrupted' | 'failed'
  ): Promise<ChatTurnSettlement | null> {
    return this.runCriticalTransportMutation(() => this.settle(threadId, turnId, outcome))
  }

  resumeInterrupted(threadId: string): ChatTurnSubmission | null {
    const state = this.state(threadId)
    if (state.pausedReason !== 'interrupted') return null
    state.pausedReason = null
    state.items = state.items.map((item) => ({
      ...item,
      submission: { ...item.submission, clientUserMessageId: crypto.randomUUID() },
      pausedReason: null,
    }))
    if (state.activeTurnId || state.items.length === 0) {
      if (state.items.length > 0 || state.startPending) this.changed(threadId)
      else this.emit(threadId)
      return null
    }
    const next = state.items[0]
    if (!next) return null
    next.delivery = 'pendingStart'
    state.startPending = next.submission
    this.changed(threadId)
    return next.submission
  }

  async resumeInterruptedForTransport(threadId: string): Promise<ChatTurnSubmission | null> {
    return this.runCriticalTransportMutation(() => this.resumeInterrupted(threadId))
  }

  recoverAfterReplay(threadId: string): ChatSubmissionRoute | null {
    const state = this.state(threadId)
    if (state.pausedReason) return null
    if (state.activeTurnId) {
      const pendingSteer = state.items.find((item) => item.delivery === 'pendingSteer')
      if (pendingSteer) this.markSubmissionUncertain(threadId, pendingSteer.submission.clientUserMessageId)
      return null
    }
    if (state.startPending) {
      this.markSubmissionUncertain(threadId, state.startPending.clientUserMessageId)
      return null
    }
    const next = state.items[0]
    if (!next) return null
    next.delivery = 'pendingStart'
    state.startPending = next.submission
    this.changed(threadId)
    return { kind: 'start', submission: next.submission }
  }

  async recoverAfterReplayForTransport(threadId: string): Promise<ChatSubmissionRoute | null> {
    return this.runCriticalTransportMutation(() => this.recoverAfterReplay(threadId))
  }

  snapshot(threadId: string): ChatTurnQueueSnapshot {
    const cached = this.snapshots.get(threadId)
    if (cached) return cached
    const state = this.state(threadId)
    const snapshot: ChatTurnQueueSnapshot = {
      activeTurnId: state.activeTurnId,
      startPending: state.startPending !== null,
      pendingSteers: state.items.filter(
        (item) => item.delivery === 'pendingSteer' || item.delivery === 'acceptedSteer'
      ).length,
      queuedMessages: state.items.filter((item) => item.delivery === 'queued').length,
      interruptPending: state.interruptPending,
      queueingPreference: this.queueingPreference,
      pausedReason: state.pausedReason,
      supported: this.supported,
      unsupportedReason: this.unsupportedReason,
      items: state.items.filter((item) => item.delivery !== 'acceptedSteer').map(copyItem),
    }
    this.snapshots.set(threadId, snapshot)
    return snapshot
  }

  hasPendingWork(threadId: string): boolean {
    const state = this.threads.get(threadId)
    return Boolean(
      state &&
        (state.activeTurnId || state.startPending || state.items.length || state.interruptPending)
    )
  }

  deleteIdle(threadId: string): void {
    if (!this.hasPendingWork(threadId)) {
      this.threads.delete(threadId)
      this.snapshots.delete(threadId)
    }
  }

  clear(): void {
    this.threads.clear()
    this.snapshots.clear()
    this.changed(undefined, true)
  }
}
