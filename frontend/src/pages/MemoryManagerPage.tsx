/**
 * MemoryManagerPage (PR D)
 *
 * Current-user surface for the agent's curated long-term memory. Composes:
 *   - Tabs              → filter by memory_type (one tab per MEMORY_TYPES)
 *   - MemoryCard list   → render rows for the active filter
 *   - Create / Edit / Delete dialogs → mutate via the admin endpoints
 *   - DreamRunButton    → trigger consolidation
 *   - MemoryHistoryDialog → inspect supersede chain
 *
 * Auth gating happens upstream in `RequireUser`.
 */

import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { MemoryCard } from '@/components/memory/MemoryCard'
import { MemoryCreateDialog } from '@/components/memory/MemoryCreateDialog'
import { MemoryDeleteDialog } from '@/components/memory/MemoryDeleteDialog'
import { MemoryEditDialog } from '@/components/memory/MemoryEditDialog'
import { MemoryHistoryDialog } from '@/components/memory/MemoryHistoryDialog'
import { MEMORY_TYPES } from '@/components/memory/memoryTypes'
import { Button } from '@/components/ui/Button'
import { Card, CardContent } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useCuratedList } from '@/hooks/useCuratedMemory'
import { UserApiError } from '@/lib/userClient'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { Plus, RefreshCw, Sparkles } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'

const ALL_TYPES_KEY = '__all__'

interface MemoryListBodyProps {
  isLoading: boolean
  error: unknown
  memories: CuratedMemoryItem[]
  memoryTypeFilter?: string
  onEdit: (memory: CuratedMemoryItem) => void
  onDelete: (memory: CuratedMemoryItem) => void
  onShowHistory: (id: string) => void
}

function MemoryListBody({
  isLoading,
  error,
  memories,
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
      error instanceof UserApiError ? error.message : 'Failed to load curated memories.'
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
          No curated memories{suffix} for your account.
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

export function MemoryManagerPage() {
  const { me } = useUserAuth()
  const userId = me?.id ?? null
  const [activeType, setActiveType] = useState<string>(ALL_TYPES_KEY)
  const [createOpen, setCreateOpen] = useState(false)
  const [editing, setEditing] = useState<CuratedMemoryItem | null>(null)
  const [deleting, setDeleting] = useState<CuratedMemoryItem | null>(null)
  const [historyId, setHistoryId] = useState<string | null>(null)

  const memoryTypeFilter = activeType === ALL_TYPES_KEY ? undefined : activeType
  const list = useCuratedList(
    {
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
            <Button type="button" variant="outline" size="sm" asChild data-testid="dream-page-link">
              <Link to="/memory/dream">
                <Sparkles className="mr-1.5 h-3.5 w-3.5" />
                Dream profile
              </Link>
            </Button>
          </>
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        <div className="mb-4">
          <p className="text-sm text-zinc-500">
            Curate the long-term memory Vestry keeps for your own account. Edits create new
            versions; deletes are permanent.
          </p>
        </div>

        <div className="mb-4 flex justify-end">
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

        {/* ── Body ──────────────────────────────────────────────────────── */}
        <div>
          <div className="min-w-0">
            {!userId ? (
              <Card>
                <CardContent className="py-10 text-center text-sm text-zinc-500">
                  Sign in to view your curated memories.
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
                    memoryTypeFilter={memoryTypeFilter}
                    onEdit={setEditing}
                    onDelete={setDeleting}
                    onShowHistory={setHistoryId}
                  />
                </TabsContent>
              </Tabs>
            )}
          </div>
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
        />
        <MemoryDeleteDialog
          open={deleting !== null}
          onOpenChange={(open) => {
            if (!open) setDeleting(null)
          }}
          memory={deleting}
        />
        <MemoryHistoryDialog
          open={historyId !== null}
          onOpenChange={(open) => {
            if (!open) setHistoryId(null)
          }}
          memoryId={historyId}
        />
      </div>
    </div>
  )
}
