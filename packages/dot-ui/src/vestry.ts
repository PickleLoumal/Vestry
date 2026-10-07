import type { DotMessage, SendRequest } from './contracts.js';

/** Structural subset of ChatPage/types.ts; richer host rows stay intact in the projection. */
export interface VestryMessage {
  id: number;
  role: 'user' | 'strategist' | 'system';
  content: string;
  timestamp: string;
  clientUserMessageId?: string;
  mentions?: readonly unknown[];
  images?: readonly unknown[];
  files?: readonly unknown[];
  document?: unknown;
  attribution?: unknown;
  memoryCitation?: unknown;
  liveEvidence?: readonly unknown[];
  postHocVerification?: unknown;
  artifacts?: readonly unknown[];
  proposalGroups?: readonly unknown[];
  toolPermissions?: readonly unknown[];
  runTimeline?: readonly unknown[];
}
export type VestryProjection<T extends VestryMessage> =
  | { kind: 'native'; original: T; message: DotMessage }
  | { kind: 'vestry'; original: T; reasons: string[] };
const richFields = ['mentions', 'images', 'files', 'document', 'attribution', 'memoryCitation',
  'liveEvidence', 'postHocVerification', 'artifacts', 'proposalGroups', 'toolPermissions', 'runTimeline'] as const;

/** Audit/selection boundary, never a filter that silently discards structured rows. */
export function projectVestryTranscript<T extends VestryMessage>(rows: readonly T[], roomId: string, accountUserId: string): VestryProjection<T>[] {
  return rows.map(original => {
    const reasons: string[] = [];
    if (original.role === 'strategist') reasons.push('canonical-answer-renderer');
    for (const field of richFields) {
      const value = original[field];
      if (value != null && (!Array.isArray(value) || value.length > 0)) reasons.push(field);
    }
    if (reasons.length) return { kind: 'vestry', original, reasons };
    const self = original.role === 'user';
    return { kind: 'native', original, message: {
      id: original.clientUserMessageId ?? `vestry:${roomId}:${original.id}`, roomId,
      role: self ? 'user' : 'system', self,
      senderId: self ? accountUserId : 'system', senderName: self ? 'You' : '', senderAeonId: null,
      text: original.content, preview: original.content, createdAt: original.timestamp,
      updatedAt: '', deletedAt: '', externalSource: null, attachments: [], reactions: [],
      deliveryState: '', deliveryError: '', requestId: original.clientUserMessageId ?? '', replyTo: null,
    } };
  });
}
export class VestryFeatureUnavailableError extends Error {
  readonly features: readonly string[];
  constructor(features: readonly string[]) {
    super(`Keep these features in the canonical Vestry surface: ${features.join(', ')}`);
    this.name = 'VestryFeatureUnavailableError';
    this.features = features;
  }
}
/** Produces ChatTurnSubmission identity fields. The existing queue/controller still owns submission and settlement. */
export function toVestryTextSubmission(request: SendRequest): { clientUserMessageId: string; query: string; mentions: never[] } {
  const unavailable: string[] = [];
  if (request.attachmentIds?.length) unavailable.push('attachments');
  if (request.replyToMessageId) unavailable.push('reply-context');
  if (request.pageContext != null) unavailable.push('page-context');
  if (unavailable.length) throw new VestryFeatureUnavailableError(unavailable);
  if (!request.requestId || !request.text.trim()) throw Error('Vestry requires a stable request identity and non-empty text');
  return { clientUserMessageId: request.requestId, query: request.text, mentions: [] };
}

export type VestryCharacterActivity = 'none' | 'thinking' | 'working' | 'needs-input' | 'ready' | 'paused' | 'error';
/** A semantic mapping for the future original activity renderer; no second answer/turn state machine. */
export function describeVestryActivity(state: { active: boolean; permissionPending?: boolean; proposalPending?: boolean; paused?: boolean; failed?: boolean; complete?: boolean }): VestryCharacterActivity {
  if (state.failed) return 'error';
  if (state.permissionPending || state.proposalPending) return 'needs-input';
  if (state.paused) return 'paused';
  if (state.complete) return 'ready';
  return state.active ? 'thinking' : 'none';
}
