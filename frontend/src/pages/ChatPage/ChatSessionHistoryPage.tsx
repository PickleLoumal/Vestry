import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { useUserAuth } from '@/contexts/UserAuthContext'
import {
  SESSION_STORAGE_KEY,
  getStorageItem,
  scopedChatStorageKey,
  setStorageItem,
} from '@/pages/ChatPage/chatStreamUtils'
import { Search01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { Plus } from '@/components/icons/AppIcons'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router'
import { ChatSessionSidebar } from './ChatSessionSidebar'

export function ChatSessionHistoryPage() {
  const navigate = useNavigate()
  const { me } = useUserAuth()
  const activeSessionStorageKey = useMemo(
    () => scopedChatStorageKey(SESSION_STORAGE_KEY, me?.id),
    [me?.id]
  )
  const [searchQuery, setSearchQuery] = useState('')
  const [refreshTrigger, setRefreshTrigger] = useState(0)
  const [currentSessionId, setCurrentSessionId] = useState(() => {
    return getStorageItem(activeSessionStorageKey) ?? ''
  })

  useEffect(() => {
    setCurrentSessionId(getStorageItem(activeSessionStorageKey) ?? '')
  }, [activeSessionStorageKey])

  const handleSessionSelect = useCallback(
    (sessionId: string) => {
      setStorageItem(activeSessionStorageKey, sessionId)
      setCurrentSessionId(sessionId)
      navigate('/chat')
    },
    [activeSessionStorageKey, navigate]
  )

  const handleNewSession = useCallback(() => {
    navigate('/chat?new=1')
  }, [navigate])

  const handleSessionDeleted = useCallback(
    (sessionId: string) => {
      if (sessionId === currentSessionId) {
        setCurrentSessionId('')
      }
      setRefreshTrigger((prev) => prev + 1)
    },
    [currentSessionId]
  )

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden bg-background text-foreground">
      <div className="flex h-[45px] shrink-0 items-center justify-end bg-background/95 px-4 py-0 backdrop-blur supports-[backdrop-filter]:bg-background/60">
        <Button
          type="button"
          variant="outline"
          className="h-7 gap-1.5 rounded-[7px] supports-[corner-shape:squircle]:rounded-[calc(7px*1.8)] px-2.5 text-[12px] font-normal tracking-[-0.01em]"
          aria-label="Start new chat session"
          onClick={handleNewSession}
        >
          <Plus className="size-3.5" aria-hidden />
          New session
        </Button>
      </div>

      <main className="flex min-h-0 flex-1 flex-col gap-4 p-4" aria-label="Chat history">
        <div className="min-h-0 flex-1 overflow-hidden">
          <ChatSessionSidebar
            preferenceScope={me?.id}
            currentSessionId={currentSessionId}
            refreshTrigger={refreshTrigger}
            searchQuery={searchQuery}
            onNewSession={handleNewSession}
            onSessionDeleted={handleSessionDeleted}
            onSessionArchived={handleSessionDeleted}
            onSessionSelect={handleSessionSelect}
            onAutomationSelect={(automationId) => navigate(`/automations/${automationId}`)}
            headerClassName="px-0 pb-4 pt-0"
            header={
              <div className="relative">
                <HugeiconsIcon
                  icon={Search01Icon}
                  size={16}
                  strokeWidth={1.6}
                  className="pointer-events-none absolute left-3 top-1/2 z-10 -translate-y-1/2 text-muted-foreground"
                  aria-hidden
                />
                <Input
                  type="search"
                  placeholder="Search sessions"
                  value={searchQuery}
                  onChange={(event) => setSearchQuery(event.target.value)}
                  className="h-10 rounded-[10px] border-border/70 bg-background pl-9 text-[13px] shadow-none focus-visible:ring-0 focus-visible:ring-offset-0 [&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none"
                  aria-label="Search sessions"
                />
              </div>
            }
          />
        </div>
      </main>
    </div>
  )
}
