import type { Dispatch, SetStateAction } from 'react'

export type ChatSessionPanelApi = {
  sessionId: string
  sessionRefreshTrigger: number
  onSessionSelect: (sessionId: string) => void | Promise<void>
  onNewSession: () => void
  onSessionDeleted?: (sessionId: string) => void
}

export type AppLayoutChatOutletContext = {
  chatHistoryOpen: boolean
  setChatHistoryOpen: Dispatch<SetStateAction<boolean>>
  setChatSessionApi: Dispatch<SetStateAction<ChatSessionPanelApi | null>>
}
