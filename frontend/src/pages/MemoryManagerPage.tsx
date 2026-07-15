/**
 * MemoryManagerPage (PR D)
 *
 * Current-user surface for the agent's curated long-term memory. Composes:
 *   - Filter chips      → filter by memory_type
 *   - MemoryCard list   → render rows for the active filter
 *   - Create dialog     → mutate via the admin endpoints
 *   - Detail dialog     → inspect the full memory body
 *   - Dream profile link → edit the profile maintained by the Dream automation
 *
 * Auth gating happens upstream in `RequireUser`.
 */

import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { MEMORY_CARD_SURFACE_CLASS, MemoryCard } from '@/components/memory/MemoryCard'
import { MemoryCreateDialog } from '@/components/memory/MemoryCreateDialog'
import { MemoryDetailDialog } from '@/components/memory/MemoryDetailDialog'
import { MEMORY_TYPES } from '@/components/memory/memoryTypes'
import { Button } from '@/components/ui/Button'
import { Card, CardContent } from '@/components/ui/Card'
import { Skeleton } from '@/components/ui/skeleton'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useCuratedList } from '@/hooks/useCuratedMemory'
import { UserApiError } from '@/lib/userClient'
import { cn } from '@/lib/utils'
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
  onOpen: (memory: CuratedMemoryItem) => void
}

function MemoryListBody({
  isLoading,
  error,
  memories,
  memoryTypeFilter,
  onOpen,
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
      <Card className={MEMORY_CARD_SURFACE_CLASS}>
        <CardContent className="py-6 text-sm text-red-900">{message}</CardContent>
      </Card>
    )
  }
  if (memories.length === 0) {
    const suffix = memoryTypeFilter ? ` of type "${memoryTypeFilter}"` : ''
    return (
      <Card className={MEMORY_CARD_SURFACE_CLASS}>
        <CardContent className="py-10 text-center text-sm text-zinc-500">
          No curated memories{suffix} for your account.
        </CardContent>
      </Card>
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

  const list = useCuratedList({}, { enabled: Boolean(userId) })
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
              <Link to="/settings/memory/dream">
                <Sparkles className="mr-1.5 h-3.5 w-3.5" />
                Dream profile
              </Link>
            </Button>
          </>
        }
      />
      <main
        className="min-h-0 flex-1 overflow-y-auto px-8 pb-20 pt-10 lg:px-16 lg:pt-12"
        aria-label="Memory workspace"
      >
        <div className="mx-auto flex w-full max-w-4xl flex-col select-none [&_input]:select-text [&_textarea]:select-text">
          <header className="mb-8">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">Memory</h1>
            <p className="mt-2 max-w-xl text-sm leading-6 text-zinc-500">
              Review and manage the facts Vestry remembers about you.
            </p>
          </header>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap gap-2">
              {userId
                ? filterOptions.map((filter) => {
                    const selected = activeType === filter.value
                    return (
                      <Button
                        key={filter.value}
                        type="button"
                        variant={selected ? 'secondary' : 'outline'}
                        size="sm"
                        aria-pressed={selected}
                        onClick={() => setActiveType(filter.value)}
                        data-testid={filter.testId}
                        className={cn(
                          'gap-2 rounded-full px-3',
                          selected ? 'border-zinc-300 bg-zinc-100 text-zinc-950' : 'bg-white'
                        )}
                      >
                        <span>{filter.label}</span>
                        <span className="text-xs text-zinc-500">{filter.count}</span>
                      </Button>
                    )
                  })
                : null}
            </div>
            <Button
              type="button"
              size="sm"
              onClick={() => setCreateOpen(true)}
              disabled={!userId}
              data-testid="memory-create-open"
              className="gap-2 rounded-full px-3"
            >
              <Plus className="size-3.5" />
              New memory
            </Button>
          </div>

          <div className="mt-6 min-w-0">
            {!userId ? (
              <Card className={MEMORY_CARD_SURFACE_CLASS}>
                <CardContent className="py-10 text-center text-sm text-zinc-500">
                  Sign in to view your curated memories.
                </CardContent>
              </Card>
            ) : (
              <div className="flex flex-col gap-4">
                <MemoryListBody
                  isLoading={list.isLoading}
                  error={list.error}
                  memories={displayedMemories}
                  memoryTypeFilter={memoryTypeFilter}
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
      />
    </div>
  )
}
