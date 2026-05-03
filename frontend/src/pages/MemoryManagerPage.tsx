/**
 * MemoryManagerPage (PR D)
 *
 * Operator surface for the agent's curated long-term memory. Composes:
 *
 *   - UserCombobox      → pick / type a user_id
 *   - Tabs              → filter by memory_type (one tab per MEMORY_TYPES)
 *   - MemoryCard list   → render rows for the active filter
 *   - Create / Edit / Delete dialogs → mutate via the admin endpoints
 *   - DreamRunButton    → trigger consolidation
 *   - MemoryHistoryDialog → inspect supersede chain
 *
 * Auth + feature-flag gating happens upstream in `RequireAdmin`
 * (`requireFlag="curated_enabled"`), so this component can assume a
 * signed-in admin is present.
 */

import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { DreamInspector } from '@/components/memory/DreamInspector'
import { DreamRunButton } from '@/components/memory/DreamRunButton'
import { MemoryCard } from '@/components/memory/MemoryCard'
import { MemoryCreateDialog } from '@/components/memory/MemoryCreateDialog'
import { MemoryDeleteDialog } from '@/components/memory/MemoryDeleteDialog'
import { MemoryEditDialog } from '@/components/memory/MemoryEditDialog'
import { MemoryHistoryDialog } from '@/components/memory/MemoryHistoryDialog'
import { UserCombobox } from '@/components/memory/UserCombobox'
import { MEMORY_TYPES } from '@/components/memory/memoryTypes'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/Card'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useAdminAuth } from '@/contexts/AdminAuthContext'
import { useCuratedList } from '@/hooks/useCuratedMemory'
import { AdminApiError } from '@/lib/adminClient'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { Plus, RefreshCw } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'

const ALL_TYPES_KEY = '__all__'
const NARROW_SCREEN_QUERY = '(max-width: 1023px)'

interface MemoryListBodyProps {
  isLoading: boolean
  error: unknown
  memories: CuratedMemoryItem[]
  userId: string
  memoryTypeFilter?: string
  onEdit: (memory: CuratedMemoryItem) => void
  onDelete: (memory: CuratedMemoryItem) => void
  onShowHistory: (id: string) => void
}

function MemoryListBody({
  isLoading,
  error,
  memories,
  userId,
  memoryTypeFilter,
  onEdit,
  onDelete,
  onShowHistory,
}: MemoryListBodyProps) {
  if (isLoading) {
    return (
      <div className="space-y-3">
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-32 w-full" />
        <Skeleton className="h-32 w-full" />
      </div>
    )
  }
  if (error) {
    const message =
      error instanceof AdminApiError ? error.message : 'Failed to load curated memories.'
    return (
      <Card className="border-red-200 bg-red-50">
        <CardContent className="py-6 text-sm text-red-900">{message}</CardContent>
      </Card>
    )
  }
  if (memories.length === 0) {
    const suffix = memoryTypeFilter ? ` of type "${memoryTypeFilter}"` : ''
    return (
      <Card>
        <CardContent className="py-10 text-center text-sm text-zinc-500">
          No curated memories{suffix} for {userId}.
        </CardContent>
      </Card>
    )
  }
  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-2" data-testid="memory-list">
      {memories.map((memory) => (
        <MemoryCard
          key={memory.id}
          memory={memory}
          onEdit={() => onEdit(memory)}
          onDelete={() => onDelete(memory)}
          onShowHistory={() => onShowHistory(memory.id)}
        />
      ))}
    </div>
  )
}

function readMediaQuery(query: string): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  return window.matchMedia(query).matches
}

function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(() => readMediaQuery(query))

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return undefined
    const media = window.matchMedia(query)
    const handleChange = () => setMatches(media.matches)
    handleChange()
    if (media.addEventListener) {
      media.addEventListener('change', handleChange)
    } else {
      media.addListener?.(handleChange)
    }
    return () => {
      if (media.removeEventListener) {
        media.removeEventListener('change', handleChange)
      } else {
        media.removeListener?.(handleChange)
      }
    }
  }, [query])

  return matches
}

export function MemoryManagerPage() {
  const { me } = useAdminAuth()
  const isNarrowScreen = useMediaQuery(NARROW_SCREEN_QUERY)
  const [userId, setUserId] = useState<string | null>(null)
  const [activeType, setActiveType] = useState<string>(ALL_TYPES_KEY)
  const [createOpen, setCreateOpen] = useState(false)
  const [editing, setEditing] = useState<CuratedMemoryItem | null>(null)
  const [deleting, setDeleting] = useState<CuratedMemoryItem | null>(null)
  const [historyId, setHistoryId] = useState<string | null>(null)
  const [selectedDreamRunId, setSelectedDreamRunId] = useState<string | null>(null)
  const [dreamInspectorOpen, setDreamInspectorOpen] = useState(false)
  const previousUserIdRef = useRef<string | null>(null)

  // Pre-select the canonical owner from /admin/auth/me so a fresh page
  // load doesn't dump the operator on a "Pick an existing user…" empty
  // state. Only fires once: an explicit setUserId(null) (no-op today)
  // would correctly re-arm, but switching to a different user_id will
  // not be overwritten because this guard is `userId === null`.
  useEffect(() => {
    if (userId === null && me?.default_user_id) {
      setUserId(me.default_user_id)
    }
  }, [userId, me?.default_user_id])

  useEffect(() => {
    if (previousUserIdRef.current === userId) return
    previousUserIdRef.current = userId
    setSelectedDreamRunId(null)
  }, [userId])

  const memoryTypeFilter = activeType === ALL_TYPES_KEY ? undefined : activeType
  const list = useCuratedList(
    {
      user_id: userId ?? undefined,
      memory_type: memoryTypeFilter,
    },
    { enabled: Boolean(userId) }
  )

  // Group memories by type for the per-tab counts. We always fetch with the
  // filter applied (server-side), but for the count badges in the tab list
  // we need the un-filtered counts. Keeping it simple: derive a per-type
  // count from the current page's payload only.
  const groupedCounts = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const item of list.data?.memories ?? []) {
      counts[item.memory_type] = (counts[item.memory_type] ?? 0) + 1
    }
    return counts
  }, [list.data?.memories])

  const displayedMemories = list.data?.memories ?? []
  const showMobileInspector = isNarrowScreen && dreamInspectorOpen

  return (
    <div className="flex h-full w-full flex-col bg-white">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Memory' }]}
        actions={
          <>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => list.refetch()}
              disabled={!userId || list.isFetching}
              data-testid="memory-refresh"
            >
              <RefreshCw
                className={`mr-1.5 h-3.5 w-3.5 ${list.isFetching ? 'animate-spin' : ''}`}
              />
              Refresh
            </Button>
            {isNarrowScreen ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setDreamInspectorOpen(true)}
                disabled={!userId}
                data-testid="dream-inspector-mobile-open"
              >
                Inspect Dream
              </Button>
            ) : null}
            <DreamRunButton
              userId={userId}
              onRunCreated={(run) => {
                setSelectedDreamRunId(run.id)
                if (isNarrowScreen) {
                  setDreamInspectorOpen(true)
                }
              }}
            />
          </>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        <div className="mb-4">
          <p className="text-sm text-zinc-500">
            Curate the long-term memory the AI keeps about each user. Edits create new versions
            (audit trail preserved); deletes are permanent.
          </p>
        </div>

        {/* ── User picker + Create ───────────────────────────────────────── */}
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm">User</CardTitle>
            <CardDescription>
              Pick an existing user with curated memories, or type a new user_id.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="flex flex-wrap items-center gap-3">
              <UserCombobox
                value={userId}
                onChange={setUserId}
                className="w-full max-w-sm"
                id="memory-user-combobox"
              />
              <Button
                type="button"
                size="sm"
                onClick={() => setCreateOpen(true)}
                disabled={!userId}
                data-testid="memory-create-open"
              >
                <Plus className="mr-1.5 h-3.5 w-3.5" />
                New memory
              </Button>
            </div>
          </CardContent>
        </Card>

        {/* ── Body ──────────────────────────────────────────────────────── */}
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
          <div className="min-w-0">
            {!userId ? (
              <Card>
                <CardContent className="py-10 text-center text-sm text-zinc-500">
                  Select a user above to view their curated memories.
                </CardContent>
              </Card>
            ) : (
              <Tabs
                value={activeType}
                onValueChange={setActiveType}
                className="flex flex-1 flex-col"
              >
                <TabsList className="flex w-fit flex-wrap">
                  <TabsTrigger value={ALL_TYPES_KEY} data-testid="memory-tab-all">
                    All
                    {list.data?.count ? (
                      <span className="ml-1.5 text-[10px] text-zinc-500">({list.data.count})</span>
                    ) : null}
                  </TabsTrigger>
                  {MEMORY_TYPES.map((meta) => (
                    <TabsTrigger
                      key={meta.value}
                      value={meta.value}
                      data-testid={`memory-tab-${meta.value}`}
                    >
                      {meta.label}
                      {groupedCounts[meta.value] ? (
                        <span className="ml-1.5 text-[10px] text-zinc-500">
                          ({groupedCounts[meta.value]})
                        </span>
                      ) : null}
                    </TabsTrigger>
                  ))}
                </TabsList>

                <TabsContent value={activeType} className="flex-1">
                  <MemoryListBody
                    isLoading={list.isLoading}
                    error={list.error}
                    memories={displayedMemories}
                    userId={userId}
                    memoryTypeFilter={memoryTypeFilter}
                    onEdit={setEditing}
                    onDelete={setDeleting}
                    onShowHistory={setHistoryId}
                  />
                </TabsContent>
              </Tabs>
            )}
          </div>
          {!isNarrowScreen ? (
            <DreamInspector
              userId={userId}
              selectedRunId={selectedDreamRunId}
              onSelectedRunIdChange={setSelectedDreamRunId}
              onMemoryClick={setHistoryId}
            />
          ) : null}
        </div>

        {/* ── Dialogs ───────────────────────────────────────────────────── */}
        <MemoryCreateDialog
          open={createOpen}
          onOpenChange={setCreateOpen}
          userId={userId}
          initialType={memoryTypeFilter}
        />
        <MemoryEditDialog
          open={editing !== null}
          onOpenChange={(open) => {
            if (!open) setEditing(null)
          }}
          memory={editing}
          userId={userId}
        />
        <MemoryDeleteDialog
          open={deleting !== null}
          onOpenChange={(open) => {
            if (!open) setDeleting(null)
          }}
          memory={deleting}
          userId={userId}
        />
        <MemoryHistoryDialog
          open={historyId !== null}
          onOpenChange={(open) => {
            if (!open) setHistoryId(null)
          }}
          memoryId={historyId}
        />
        <Dialog
          open={showMobileInspector}
          onOpenChange={(open) => {
            if (!open) setDreamInspectorOpen(false)
          }}
        >
          <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-xl">
            <DialogHeader>
              <DialogTitle>Dream inspector</DialogTitle>
              <DialogDescription>
                Live run state, recent history, and validated ops.
              </DialogDescription>
            </DialogHeader>
            {showMobileInspector ? (
              <DreamInspector
                userId={userId}
                selectedRunId={selectedDreamRunId}
                onSelectedRunIdChange={setSelectedDreamRunId}
                onMemoryClick={(memoryId) => {
                  setHistoryId(memoryId)
                  setDreamInspectorOpen(false)
                }}
              />
            ) : null}
          </DialogContent>
        </Dialog>
      </div>
    </div>
  )
}
