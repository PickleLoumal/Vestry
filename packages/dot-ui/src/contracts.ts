/** Native kc/mc/cc/_c contracts, pinned to Codex 26.928.20755. */
export type ColorMode = 'light' | 'dark';
export type DeliveryState = '' | 'pending' | 'failed' | 'unknown';
export interface DotReaction {
  emoji: string;
  count: number;
  reacted: boolean;
  accountUserIds: string[];
}
export interface DotReply {
  messageId: string;
  text: string;
  author: string;
}
export interface DotMessage {
  id: string;
  roomId: string;
  role: 'user' | 'assistant' | 'system';
  self: boolean;
  senderId: string;
  senderName: string;
  senderAeonId: string | null;
  text: string;
  preview: string;
  createdAt: string;
  updatedAt: string;
  deletedAt: string;
  externalSource: null;
  attachments: Record<string, unknown>[];
  reactions: DotReaction[];
  deliveryState: DeliveryState;
  deliveryError: string;
  requestId: string;
  replyTo: DotReply | null;
}
export interface DotRoom {
  id: string;
  type: 'DM';
  aeon_id: string;
  lifecycleState: 'active';
  members: { id: string; name: string; aeon_id: string | null }[];
  latestMessages: DotMessage[];
  unread: boolean;
  lastReadAt: string;
  assistantParticipant: boolean;
}
export interface MessageQuery {
  before?: string;
  after?: string;
  cursor?: string;
  limit?: number;
}
export interface MessagePage {
  messages: DotMessage[];
  before: string | null;
  after: string | null;
}
export interface SendRequest {
  roomId: string;
  requestId: string;
  text: string;
  attachmentIds?: string[];
  replyToMessageId?: string;
  pageContext?: unknown;
}
export interface RequestContext { signal: AbortSignal }
export interface DotTransport {
  getRoom(roomId: string, context: RequestContext): Promise<{ room: DotRoom; page?: MessagePage }>;
  messages(roomId: string, query: MessageQuery, context: RequestContext): Promise<MessagePage>;
  send(request: SendRequest, options: { retry?: boolean }, context: RequestContext): Promise<DotMessage>;
  markRead(roomId: string, context: RequestContext): Promise<void>;
  sendTyping(roomId: string, typing: boolean, context: RequestContext): Promise<void>;
  react(roomId: string, messageId: string, emoji: string | null, context: RequestContext): Promise<DotReaction[]>;
  subscribe(listener: (update: DotUpdate) => void, connected: (value: boolean) => void): () => void;
}
export type DotUpdate =
  | { type: 'typing'; roomId: string; receivedAt: number; accountUserId: string; typing: boolean }
  | { type: 'message-added' | 'message'; roomId: string; receivedAt: number; messageId: string; accountUserId?: string }
  | { type: 'resync' | 'typing-reset'; receivedAt: number }
  | { type: 'room'; roomId: string; receivedAt: number };
export interface CharacterOptions {
  /** Exact original appearance bytes, maximum 65536 bytes; no saved-image substitute. */
  state?: Uint8Array;
  /** Used only when state is absent. First built-in preset is the source default. */
  presetId?: string;
  allowDrag?: boolean;
  framing?: 'content' | 'activity';
}
export interface DotOptions {
  mode: 'chat' | 'character';
  roomId: string;
  accountUserId: string;
  name?: string;
  locale?: string;
  colorMode?: ColorMode;
  active?: boolean;
  character?: CharacterOptions;
  initialMessages?: DotMessage[];
  initialMessageEntrance?: 'ready';
}
export type DotEvent =
  | { type: 'ready' }
  | { type: 'character-ready' }
  | { type: 'error'; message: string }
  | { type: 'open-link'; url: string };
export interface DotFrameOptions {
  /** Same-origin static runtime/frame.html; never a dev-server port inside the SDK. */
  runtimeUrl: string;
  options: DotOptions;
  transport?: DotTransport;
  title?: string;
  onEvent?: (event: DotEvent) => void;
}
export interface DotFrameHandle {
  readonly element: HTMLIFrameElement;
  readonly ready: Promise<void>;
  update(options: Partial<Pick<DotOptions, 'colorMode' | 'active' | 'character'>>): Promise<void>;
  setDraft(text: string): Promise<void>;
  sendDraft(): Promise<void>;
  reaction(): Promise<{ reaction: 0 | 1 | 2 | 3 }>;
  replay(): Promise<void>;
  destroy(): void;
}
