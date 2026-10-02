import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { DreamProfilePreview } from '@/components/memory/DreamProfilePreview'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useDreamProfile } from '@/hooks/useDreamProfile'
import { memoryNotFound, useMemoryFile, useMemoryFiles } from '@/hooks/useMemoryFiles'
import { useState } from 'react'
import { Link } from 'react-router'
import type { MemoryFileResponse } from '@/shared/api/generated/model'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

function memoryBody(file?: MemoryFileResponse) {
  const content = file?.content ?? ''
  // These are Codex's native file headers, not the memory's prose.
  if (file?.path.startsWith('rollout_summaries/')) {
    return content.replace(
      /^(?:(?:thread_id|updated_at|rollout_path|cwd|git_branch):[^\n]*\n)+\s*/,
      ''
    )
  }
  return file?.path === 'memory_summary.md' ? content.replace(/^v1\s*\n/, '') : content
}

function memoryTitle(path: string, file?: MemoryFileResponse) {
  if (path === 'memory_summary.md') return 'Memory summary'
  const heading = memoryBody(file).match(/^#{1,6}\s+(.+)$/m)?.[1]
  if (path.startsWith('extensions/')) return heading ?? file?.source?.request ?? 'Memory update'
  return file?.source?.title ?? heading ?? 'Conversation memory'
}

function MemorySource({ file }: { file?: MemoryFileResponse }) {
  if (!file?.source) return null
  return (
    <p className="mt-3 text-xs text-zinc-500">
      Source:{' '}
      <Link
        className="underline underline-offset-2"
        to={`/chat?session=${encodeURIComponent(file.source.thread_id)}`}
      >
        {file.source.title}
      </Link>
      {' · '}
      {new Date(file.source.created_at).toLocaleString('en-US')}
    </p>
  )
}

function MemoryFileCard({
  userId,
  path,
  onOpen,
}: {
  userId: string
  path: string
  onOpen: (path: string) => void
}) {
  const file = useMemoryFile(userId, path)
  if (memoryNotFound(file.error)) return null
  return (
    <VestryCard className="p-5">
      <button
        type="button"
        onClick={() => onOpen(path)}
        className="block w-full text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/40"
      >
        <h3 className="mb-3 line-clamp-2 text-sm font-medium text-zinc-950">
          {memoryTitle(path, file.data)}
        </h3>
        {file.isPending ? (
          <Skeleton className="h-12 w-full" />
        ) : file.error ? (
          <p role="alert" className="text-sm text-zinc-500">
            Could not load this memory.
          </p>
        ) : (
          <div className="prose prose-sm prose-zinc line-clamp-4 max-w-none text-sm">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              components={{ a: ({ children }) => <span>{children}</span> }}
            >
              {path === 'memory_summary.md'
                ? 'An overview of your background, preferences, and conversation history. Open to read the full summary.'
                : memoryBody(file.data).replace(/^#{1,6}\s+[^\n]*\n\s*/, '')}
            </ReactMarkdown>
          </div>
        )}
      </button>
      <MemorySource file={file.data} />
    </VestryCard>
  )
}

function MemoryFileList({
  userId,
  path,
  title,
  onOpen,
}: {
  userId: string
  path: string
  title: string
  onOpen: (path: string) => void
}) {
  const files = useMemoryFiles(userId, path)
  const entries =
    files.data?.pages
      .flatMap((page) => page.entries)
      .filter((entry) => entry.entry_type === 'file') ?? []
  return (
    <section className="space-y-3" aria-label={title}>
      <h2 className="text-sm font-medium text-zinc-500">{title}</h2>
      {files.isPending ? (
        <Skeleton className="h-24 w-full rounded-[18px]" />
      ) : files.error && !memoryNotFound(files.error) ? (
        <div role="alert" className="text-sm text-zinc-500">
          Could not load memories.{' '}
          <Button variant="ghost" onClick={() => void files.refetch()}>
            Retry
          </Button>
        </div>
      ) : entries.length === 0 ? (
        <p className="text-sm text-zinc-400">No memories yet.</p>
      ) : (
        entries.map((entry) => (
          <MemoryFileCard key={entry.path} userId={userId} path={entry.path} onOpen={onOpen} />
        ))
      )}
      {files.hasNextPage ? (
        <Button
          variant="ghost"
          disabled={files.isFetchingNextPage}
          onClick={() => void files.fetchNextPage()}
        >
          Load more
        </Button>
      ) : null}
    </section>
  )
}

export function MemoryManagerPage() {
  const { me } = useUserAuth()
  const userId = me?.id ?? null
  const dreamProfile = useDreamProfile(userId)
  const [selectedPath, setSelectedPath] = useState<string | null>(null)
  const selectedFile = useMemoryFile(userId, selectedPath)
  return (
    <div className="flex h-full w-full flex-col bg-white">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Memory' }]} />
      <main
        className="min-h-0 flex-1 overflow-y-auto px-8 pb-20 pt-10 lg:px-16 lg:pt-12"
        aria-label="Memory workspace"
      >
        <div className="mx-auto flex w-full max-w-4xl flex-col">
          <header className="mb-8">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">Memory</h1>
          </header>
          {userId ? (
            <div className="space-y-8">
              <DreamProfilePreview
                profile={dreamProfile.data ?? null}
                isLoading={dreamProfile.isLoading}
                error={dreamProfile.error}
              />
              <MemoryFileList
                userId={userId}
                path="extensions/ad_hoc/notes"
            title="Memory updates"
                onOpen={setSelectedPath}
              />
              <MemoryFileCard userId={userId} path="memory_summary.md" onOpen={setSelectedPath} />
              <MemoryFileList
                userId={userId}
                path="rollout_summaries"
                title="Conversation memories"
                onOpen={setSelectedPath}
              />
            </div>
          ) : null}
        </div>
      </main>
      <Dialog
        open={selectedPath !== null}
        onOpenChange={(open) => {
          if (!open) setSelectedPath(null)
        }}
      >
        <DialogContent className="max-w-3xl" showClose aria-describedby={undefined}>
          <DialogTitle className="pr-8">
            {selectedPath ? memoryTitle(selectedPath, selectedFile.data) : 'Memory'}
          </DialogTitle>
          <MemorySource file={selectedFile.data} />
          <div className="max-h-[70vh] overflow-y-auto select-text">
            {selectedFile.isPending ? (
              <Skeleton className="h-24 w-full" />
            ) : selectedFile.error ? (
              <p role="alert">
                Could not load this memory.{' '}
                <Button variant="ghost" onClick={() => void selectedFile.refetch()}>
                  Retry
                </Button>
              </p>
            ) : (
              <div className="prose prose-sm prose-zinc max-w-none">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>
                  {memoryBody(selectedFile.data)}
                </ReactMarkdown>
                {selectedFile.data?.truncated ? (
                  <p role="status">This preview was shortened because the memory is too long.</p>
                ) : null}
              </div>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  )
}
