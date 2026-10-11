import { MEMORY_DIFF_STYLE, countDiffLines } from '@/components/memory/memoryDiffPresentation'
import { Button } from '@/components/ui/Button'
import { toastIcons } from '@/components/ui/toast-icons'
import type { WikiTopicChange } from '@/shared/api/generated/model'
import { Copy01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { FileDiffMetadata } from '@pierre/diffs'
import { FileDiff } from '@pierre/diffs/react'
import { useTheme } from 'next-themes'
import { Link } from 'react-router'
import { toast } from 'sonner'

export function MemoryTopicDiff({
  change,
  fileDiff,
}: { change: WikiTopicChange; fileDiff: FileDiffMetadata }) {
  const { resolvedTheme } = useTheme()
  const counts = countDiffLines(fileDiff)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(change.diff)
      toast.success('Memory changes copied', { icon: toastIcons.copy })
    } catch {
      toast.error('Unable to copy memory changes')
    }
  }
  return (
    <div className="overflow-hidden rounded-xl border border-border-soft">
      <header className="flex min-h-10 items-center justify-between gap-3 border-b border-border-soft bg-muted/50 px-3 py-1">
        <div className="flex min-w-0 items-center gap-2 text-sm">
          {change.kind === 'deleted' ? (
            <span className="truncate text-muted-foreground">{change.title}</span>
          ) : (
            <Link
              to={`/memory?topic=${encodeURIComponent(change.id)}`}
              className="truncate text-muted-foreground hover:text-foreground"
            >
              {change.title}
            </Link>
          )}
          <span className="shrink-0 tabular-nums text-emerald-ink">+{counts.additions}</span>
          <span className="shrink-0 tabular-nums text-red-ink">−{counts.deletions}</span>
        </div>
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={`Copy changes for ${change.title}`}
          onClick={() => void copy()}
        >
          <HugeiconsIcon icon={Copy01Icon} size={15} strokeWidth={1.7} aria-hidden />
        </Button>
      </header>
      <div className="max-h-96 overflow-auto bg-background">
        <FileDiff
          fileDiff={fileDiff}
          style={MEMORY_DIFF_STYLE}
          options={{
            themeType: resolvedTheme === 'dark' ? 'dark' : 'light',
            diffStyle: 'unified',
            diffIndicators: 'bars',
            disableFileHeader: true,
            hunkSeparators: 'line-info',
            lineDiffType: 'word-alt',
            overflow: 'scroll',
            stickyHeader: false,
          }}
        />
      </div>
    </div>
  )
}
