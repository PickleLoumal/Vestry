/**
 * MemoryManagerPage (PR D)
 *
 * Current-user surface for the agent's curated long-term memory. Composes:
 *   - Filter chips      → filter by memory_type
 *   - MemoryCard list   → render rows for the active filter
 *   - Create dialog     → mutate via the admin endpoints
 *   - Detail dialog     → inspect the full memory body
 *   - Dream preview     → open the profile maintained by the Dream automation
 *
 * Auth gating happens upstream in `RequireUser`.
 */

import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { DreamProfilePreview } from '@/components/memory/DreamProfilePreview'
import { MemoryCard } from '@/components/memory/MemoryCard'
import { MemoryCreateDialog } from '@/components/memory/MemoryCreateDialog'
import { MemoryDeleteDialog } from '@/components/memory/MemoryDeleteDialog'
import { MemoryDetailDialog } from '@/components/memory/MemoryDetailDialog'
import { MemoryEditDialog } from '@/components/memory/MemoryEditDialog'
import { MEMORY_TYPES } from '@/components/memory/memoryTypes'
import { Button } from '@/components/ui/Button'
import { CardContent } from '@/components/ui/Card'
import { EmptyFilterIllustration } from '@/components/ui/empty-filter-illustration'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryFilterPill } from '@/components/ui/VestryFilterPill'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { Skeleton } from '@/components/ui/skeleton'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useCuratedList, useDreamProfile } from '@/hooks/useCuratedMemory'
import { UserApiError } from '@/lib/userClient'
import type { CuratedMemoryItem } from '@/shared/api/generated/model'
import { Alert02Icon, BookOpen02Icon, PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { RefreshCw } from 'lucide-react'
import { useMemo, useState } from 'react'

const ALL_TYPES_KEY = '__all__'

interface MemoryListBodyProps {
  isLoading: boolean
  error: unknown
  memories: CuratedMemoryItem[]
  memoryTypeFilter?: string
  onCreate: () => void
  onOpen: (memory: CuratedMemoryItem) => void
}

function MemoryListBody({
  isLoading,
  error,
  memories,
  memoryTypeFilter,
  onCreate,
  onOpen,
}: MemoryListBodyProps) {
  if (isLoading) {
    return (
      <div className="space-y-3">
        <Skeleton className="h-32 w-full rounded-[18px]" />
        <Skeleton className="h-32 w-full rounded-[18px]" />
        <Skeleton className="h-32 w-full rounded-[18px]" />
      </div>
    )
  }
  if (error) {
    const message =
      error instanceof UserApiError ? error.message : 'Failed to load curated memories.'
    return (
      <VestryCard>
        <CardContent className="flex min-h-20 items-center justify-center py-6">
          <VestryStatusPill
            icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
          >
            {message}
          </VestryStatusPill>
        </CardContent>
      </VestryCard>
    )
  }
  if (memories.length === 0) {
    return (
      <VestryCard>
        <CardContent
          className="flex min-h-44 flex-col items-center justify-center gap-4 px-6 py-10 text-center"
          role="status"
        >
          {memoryTypeFilter ? (
            <EmptyFilterIllustration />
          ) : (
            <HugeiconsIcon
              icon={BookOpen02Icon}
              size={20}
              strokeWidth={1.6}
              className="text-zinc-500"
              aria-hidden
            />
          )}
          <div className="space-y-1.5">
            <p className="text-[13px] font-normal tracking-[-0.01em] text-zinc-500">
              {memoryTypeFilter ? 'No memories matching this filter' : 'No memories yet'}
            </p>
            {!memoryTypeFilter ? (
              <p className="text-[12px] leading-5 text-zinc-400">
                Add details Vestry should remember for future conversations.
              </p>
            ) : null}
          </div>
          {!memoryTypeFilter ? (
            <button
              type="button"
              onClick={onCreate}
              className="inline-flex h-7 items-center gap-1.5 rounded-[8px] border border-zinc-200 bg-white px-2.5 text-[12px] font-medium tracking-[-0.01em] text-zinc-700 transition-colors hover:bg-zinc-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300"
            >
              <HugeiconsIcon
                icon={PlusSignIcon}
                size={14}
                strokeWidth={1.8}
                className="shrink-0 text-zinc-500"
                aria-hidden
              />
              New memory
            </button>
          ) : null}
        </CardContent>
      </VestryCard>
    )
  }
  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-2" data-testid="memory-list">
      {memories.map((memory) => (
        <MemoryCard key={memory.id} memory={memory} onOpen={onOpen} />
      ))}
    </div>
  )
}

export function MemoryManagerPage() {
  const { me } = useUserAuth()
  const userId = me?.id ?? null
  const [activeType, setActiveType] = useState<string>(ALL_TYPES_KEY)
  const [createOpen, setCreateOpen] = useState(false)
  const [selectedMemory, setSelectedMemory] = useState<CuratedMemoryItem | null>(null)
  const [editingMemory, setEditingMemory] = useState<CuratedMemoryItem | null>(null)
  const [deletingMemory, setDeletingMemory] = useState<CuratedMemoryItem | null>(null)

  const list = useCuratedList({}, { enabled: Boolean(userId) })
  const dreamProfile = useDreamProfile(userId, { enabled: Boolean(userId) })
  const allMemories = useMemo(() => list.data?.memories ?? [], [list.data?.memories])

  const groupedCounts = useMemo(() => {
    const counts: Record<string, number> = {}
    for (const item of allMemories) {
      counts[item.memory_type] = (counts[item.memory_type] ?? 0) + 1
    }
    return counts
  }, [allMemories])

  const filterOptions = useMemo(
    () => [
      {
        value: ALL_TYPES_KEY,
        label: 'All',
        count: allMemories.length,
        testId: 'memory-filter-all',
      },
      ...MEMORY_TYPES.map((meta) => ({
        value: meta.value,
        label: meta.label,
        count: groupedCounts[meta.value] ?? 0,
        testId: `memory-filter-${meta.value}`,
      })),
    ],
    [allMemories.length, groupedCounts]
  )

  const memoryTypeFilter = activeType === ALL_TYPES_KEY ? undefined : activeType
  const displayedMemories = useMemo(() => {
    if (!memoryTypeFilter) return allMemories
    return allMemories.filter((memory) => memory.memory_type === memoryTypeFilter)
  }, [allMemories, memoryTypeFilter])

  return (
    <div className="flex h-full w-full flex-col bg-white">
      <AccountsWorkspaceHeader
        breadcrumbs={[{ label: 'Memory' }]}
      />
      <main
        className="min-h-0 flex-1 overflow-y-auto px-8 pb-20 pt-10 lg:px-16 lg:pt-12"
        aria-label="Memory workspace"
      >
        <div className="mx-auto flex w-full max-w-4xl flex-col select-none [&_input]:select-text [&_textarea]:select-text">
          <header className="mb-8">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">Memory</h1>
            <p className="mt-2 text-sm leading-6 text-zinc-500">
              Review and manage the facts Vestry remembers about you.
            </p>
          </header>

          {userId ? (
            <div className="mb-8">
              <DreamProfilePreview
                profile={dreamProfile.data ?? null}
                isLoading={dreamProfile.isLoading}
                error={dreamProfile.error}
              />
            </div>
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-2">
              {userId
                ? filterOptions.map((filter) => {
                    const selected = activeType === filter.value
                    return (
                      <VestryFilterPill
                        key={filter.value}
                        label={filter.label}
                        count={filter.count}
                        selected={selected}
                        onClick={() => setActiveType(filter.value)}
                        data-testid={filter.testId}
                      />
                    )
                  })
                : null}
            </div>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="icon-sm"
                onClick={() => {
                  void list.refetch()
                  void dreamProfile.refetch()
                }}
                disabled={!userId || list.isFetching || dreamProfile.isFetching}
                data-testid="memory-refresh"
                aria-label="Refresh memories"
                title="Refresh"
                className="rounded-full border-black/[0.06] text-zinc-400 hover:bg-zinc-50 hover:text-zinc-600"
              >
                <RefreshCw
                  className={`size-3 ${
                    list.isFetching || dreamProfile.isFetching ? 'animate-spin' : ''
                  }`}
                />
              </Button>
              <Button
                type="button"
                size="sm"
                onClick={() => setCreateOpen(true)}
                disabled={!userId}
                data-testid="memory-create-open"
                className="gap-2 rounded-full px-3"
              >
                <HugeiconsIcon icon={PlusSignIcon} size={14} strokeWidth={1.8} aria-hidden />
                New memory
              </Button>
            </div>
          </div>

          <div className="mt-6 min-w-0">
            {!userId ? (
              <VestryCard>
                <CardContent className="py-10 text-center text-sm text-zinc-500">
                  Sign in to view your curated memories.
                </CardContent>
              </VestryCard>
            ) : (
              <div className="flex flex-col gap-4">
                <MemoryListBody
                  isLoading={list.isLoading}
                  error={list.error}
                  memories={displayedMemories}
                  memoryTypeFilter={memoryTypeFilter}
                  onCreate={() => setCreateOpen(true)}
                  onOpen={setSelectedMemory}
                />
              </div>
            )}
          </div>
        </div>
      </main>

      {/* ── Dialogs ───────────────────────────────────────────────────── */}
      <MemoryCreateDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        userId={userId}
        initialType={memoryTypeFilter}
      />
      <MemoryDetailDialog
        open={selectedMemory !== null}
        onOpenChange={(open) => {
          if (!open) setSelectedMemory(null)
        }}
        memory={selectedMemory}
        onEdit={(memory) => {
          setSelectedMemory(null)
          setEditingMemory(memory)
        }}
        onDelete={(memory) => {
          setSelectedMemory(null)
          setDeletingMemory(memory)
        }}
      />
      <MemoryEditDialog
        open={editingMemory !== null}
        onOpenChange={(open) => {
          if (!open) setEditingMemory(null)
        }}
        memory={editingMemory}
      />
      <MemoryDeleteDialog
        open={deletingMemory !== null}
        onOpenChange={(open) => {
          if (!open) setDeletingMemory(null)
        }}
        memory={deletingMemory}
      />
    </div>
  )
}
