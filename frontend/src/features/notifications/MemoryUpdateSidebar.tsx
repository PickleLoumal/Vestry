import { SidebarTitle } from '@/components/layout/SidebarTitle'
import { WorkspaceReveal } from '@/components/chat-workspace/WorkspaceChrome'
import { countDiffLines } from '@/components/memory/memoryDiffPresentation'
import { ReviewDetailSection } from '@/components/transactions/review-detail'
import type { WikiTopicChange } from '@/shared/api/generated/model'
import {
  MemoryRevisionSourceDialog,
  type SelectedMemoryReference,
} from './MemoryRevisionSourceDialog'
import { Chatting01Icon, File01Icon, GitMergeIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { FileDiffMetadata } from '@pierre/diffs'
import { useId, useState } from 'react'
import { TriangleDownIcon } from '@radix-ui/react-icons'

export type MemoryUpdateFile = { change: WikiTopicChange; fileDiff: FileDiffMetadata }
const rowClass =
  'group -mx-2 flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left text-[13px] text-foreground transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong'

export function memoryChangeAnchor(id: string) {
  return `memory-change-${id}`
}

export function MemoryUpdateSidebar({
  files,
  notificationId,
  revisionKey,
  userId,
}: {
  files: MemoryUpdateFile[]
  notificationId: number
  revisionKey?: string
  userId: string
}) {
  const [selected, setSelected] = useState<SelectedMemoryReference | null>(null)
  const [referencesOpen, setReferencesOpen] = useState(true)
  const referencesId = useId()
  const referenceCount = files.reduce(
    (total, { change }) => total + (change.references?.length ?? 0),
    0
  )
  return (
    <aside
      aria-label="Memory update details"
      className="min-w-0 space-y-8 lg:sticky lg:top-8 lg:self-start"
    >
      <ReviewDetailSection id="memory-update-status" title="Status">
        <div className="flex items-center gap-2 py-1.5 text-[13px] text-foreground">
          <HugeiconsIcon icon={GitMergeIcon} size={16} className="text-primary" aria-hidden />
          Published
        </div>
      </ReviewDetailSection>
      <ReviewDetailSection
        id="memory-update-changes"
        title={`${files.length} ${files.length === 1 ? 'topic' : 'topics'} changed`}
      >
        <ul>
          {files.map(({ change, fileDiff }) => {
            const counts = countDiffLines(fileDiff)
            return (
              <li key={change.id}>
                <a href={`#${memoryChangeAnchor(change.id)}`} className={rowClass}>
                  <HugeiconsIcon
                    icon={File01Icon}
                    size={16}
                    className="mt-0.5 shrink-0 text-subtle"
                    aria-hidden
                  />
                  <SidebarTitle className="flex-1">{change.title}</SidebarTitle>
                  <span className="shrink-0 pt-0.5 text-xs text-muted-foreground">
                    {change.kind === 'added' ? 'Added' : change.kind === 'deleted' ? 'Deleted' : ''}
                  </span>
                  <span className="shrink-0 pt-0.5 text-xs text-emerald-ink">
                    +{counts.additions}
                  </span>
                  <span className="shrink-0 pt-0.5 text-xs text-red-ink">−{counts.deletions}</span>
                </a>
              </li>
            )
          })}
        </ul>
      </ReviewDetailSection>
      <section aria-labelledby="memory-update-references">
        <h3 id="memory-update-references">
          <button
            type="button"
            className="-mx-2 mb-2 flex items-center gap-2 rounded-lg px-2 py-1 text-[13px] text-foreground transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
            aria-expanded={referencesOpen}
            aria-label={`References ${referenceCount}`}
            aria-controls={referencesId}
            onClick={() => setReferencesOpen((value) => !value)}
          >
            References
            <span className="text-muted-foreground">{referenceCount}</span>
            <TriangleDownIcon
              className={`size-3 text-muted-foreground ${referencesOpen ? '' : '-rotate-90'}`}
              aria-hidden
            />
          </button>
        </h3>
        <WorkspaceReveal open={referencesOpen} id={referencesId}>
          {referenceCount === 0 ? (
            <p className="text-[13px] text-muted-foreground">
              No references in the changed content.
            </p>
          ) : (
            <ol className="ml-1.5 border-l border-border-soft pl-2">
              {files.flatMap(({ change }) =>
                (change.references ?? []).map((source) => (
                  <li key={`${change.id}:${source.citation}`}>
                    <button
                      type="button"
                      className="group -mx-1 flex w-[calc(100%+0.5rem)] items-center gap-2 rounded-lg px-1 py-1.5 text-left text-[13px] text-foreground transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
                      aria-label={`Source ${source.citation}: ${source.label}`}
                      onClick={() => setSelected({ topicId: change.id, source })}
                    >
                      <HugeiconsIcon
                        icon={source.path.startsWith('sessions/') ? Chatting01Icon : File01Icon}
                        size={16}
                        className="shrink-0 text-subtle"
                        aria-hidden
                      />
                      <SidebarTitle className="flex-1">{source.label}</SidebarTitle>
                    </button>
                  </li>
                ))
              )}
            </ol>
          )}
        </WorkspaceReveal>
      </section>
      <MemoryRevisionSourceDialog
        notificationId={notificationId}
        revisionKey={revisionKey}
        userId={userId}
        selected={selected}
        onClose={() => setSelected(null)}
      />
    </aside>
  )
}
