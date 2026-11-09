import { ChatTranscriptStore } from '@/pages/ChatPage/chatTranscriptStore'
import { ChatWsClient } from '@/shared/api/ws'

/** Run captured inputs through the same decoder/projector, without transport. */
export async function replaySentryFailure(failure: {
  operation: string
  identity: Record<string, unknown>
  inputs: Record<string, unknown>
}): Promise<void> {
  if (failure.operation === 'chat.transcript.replay') {
    await ChatTranscriptStore.replayDiagnostic(
      failure as unknown as Parameters<typeof ChatTranscriptStore.replayDiagnostic>[0]
    )
  } else if (failure.operation === 'chat.frame.decode') {
    ChatWsClient.parseHistoryNotifications([failure.inputs.frame])
  } else {
    throw new Error(`No offline replay for ${failure.operation}`)
  }
}
