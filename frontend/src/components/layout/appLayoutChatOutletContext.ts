import type { Dispatch, SetStateAction } from 'react'

export type ChatSessionPanelApi = {
  sessionId: string
  sessionRefreshTrigger: number
  onSessionSelect: (sessionId: string) => void | Promise<void>
  onNewSession: () => void
  onSessionDeleted?: (sessionId: string) => void
}

export type AppLayoutChatOutletContext = {
  setChatSessionApi: Dispatch<SetStateAction<ChatSessionPanelApi | null>>
}
