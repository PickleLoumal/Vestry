import {
  discardChatAttachmentAgentsSessionsSessionIdAttachmentsAttachmentIdDelete,
  uploadChatAttachmentAgentsSessionsSessionIdAttachmentsPost,
} from './generated/endpoints/agents/agents'
import type { ChatAttachmentReferenceModel } from './generated/model'

export const uploadChatAttachment = (
  sessionId: string,
  file: File
): Promise<ChatAttachmentReferenceModel> =>
  uploadChatAttachmentAgentsSessionsSessionIdAttachmentsPost(sessionId, { file })

export const discardChatAttachment = (sessionId: string, attachmentId: string): Promise<void> =>
  discardChatAttachmentAgentsSessionsSessionIdAttachmentsAttachmentIdDelete(sessionId, attachmentId)

export async function discardChatAttachments(
  sessionId: string,
  attachments: readonly ChatAttachmentReferenceModel[]
): Promise<void> {
  await Promise.all(
    attachments.map((attachment) => discardChatAttachment(sessionId, attachment.id))
  )
}
