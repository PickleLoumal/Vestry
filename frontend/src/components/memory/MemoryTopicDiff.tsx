import { TriangleDownIcon } from '@radix-ui/react-icons'
import { MEMORY_DIFF_STYLE, countDiffLines } from '@/components/memory/memoryDiffPresentation'
import { Button } from '@/components/ui/Button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { toastIcons } from '@/components/ui/toast-icons'
import type { WikiTopicChange } from '@/shared/api/generated/model'
import { Copy01Icon, TextWrapIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { FileDiffMetadata } from '@pierre/diffs'
import { FileDiff } from '@pierre/diffs/react'
import { useCallback, useState, useId } from 'react'
import { useTheme } from 'next-themes'
import { Link } from 'react-router'
import { toast } from 'sonner'

export function MemoryTopicDiff({
  change,
  fileDiff,
  expanded = false,
  collapsible = false,
  waitForRender = false,
}: {
  change: WikiTopicChange
  fileDiff: FileDiffMetadata
  expanded?: boolean
  collapsible?: boolean
  waitForRender?: boolean
}) {
  const [open, setOpen] = useState(!collapsible)
  const contentId = useId()
  const { resolvedTheme } = useTheme()
  const themeType = resolvedTheme === 'dark' ? 'dark' : 'light'
  const [wordWrap, setWordWrap] = useState(false)
  const [presented, setPresented] = useState<{
    fileDiff: FileDiffMetadata
    theme: string
  } | null>(null)
  const onPostRender = useCallback(
    (_node: HTMLElement, instance: { fileDiff?: FileDiffMetadata }, phase: string) => {
      if (phase === 'unmount' || instance.fileDiff !== fileDiff) return
      setPresented((current) =>
        current?.fileDiff === fileDiff && current.theme === themeType
          ? current
          : { fileDiff, theme: themeType }
      )
    },
    [fileDiff, themeType]
  )
  const pending =
    open && waitForRender && (presented?.fileDiff !== fileDiff || presented.theme !== themeType)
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
    <div
      className="overflow-hidden rounded-xl border border-border-soft"
      data-notification-detail-loading={pending ? true : undefined}
    >
      <header className="flex min-h-10 items-center justify-between gap-3 border-b border-border-soft bg-muted/50 px-3 py-1">
        <div className="flex min-w-0 items-center gap-2 text-sm">
          {collapsible ? (
            <button
              type="button"
              className="flex min-w-0 items-center gap-2 text-muted-foreground hover:text-foreground"
              aria-label={`${open ? 'Hide' : 'Show'} changes for ${change.title}`}
              aria-expanded={open}
              aria-controls={contentId}
              onClick={() => setOpen((value) => !value)}
            >
              <TriangleDownIcon
                className={open ? 'size-3 shrink-0' : 'size-3 shrink-0 -rotate-90'}
                aria-hidden
              />
              <span className="truncate">{change.title}</span>
            </button>
          ) : change.kind === 'deleted' ? (
            <span className="truncate text-muted-foreground">{change.title}</span>
          ) : (
            <Link
              to={`/memory?topic=${encodeURIComponent(change.id)}`}
              className="truncate text-muted-foreground hover:text-foreground"
            >
              {change.title}
            </Link>
          )}
          <span className="shrink-0 tabular-nums text-muted-foreground">+{counts.additions}</span>
          <span className="shrink-0 tabular-nums text-muted-foreground">−{counts.deletions}</span>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="Word wrap"
                aria-pressed={wordWrap}
                className={wordWrap ? 'bg-muted text-foreground' : 'text-muted-foreground'}
                onClick={() => setWordWrap((value) => !value)}
              >
                <HugeiconsIcon icon={TextWrapIcon} size={15} strokeWidth={1.7} aria-hidden />
              </Button>
            </TooltipTrigger>
            <TooltipContent>{wordWrap ? 'Disable word wrap' : 'Enable word wrap'}</TooltipContent>
          </Tooltip>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label={`Copy changes for ${change.title}`}
            onClick={() => void copy()}
          >
            <HugeiconsIcon icon={Copy01Icon} size={15} strokeWidth={1.7} aria-hidden />
          </Button>
        </div>
      </header>
      {open && (
        <div
          id={contentId}
          className={
            expanded ? 'overflow-auto bg-background' : 'max-h-96 overflow-auto bg-background'
          }
        >
          <FileDiff
            fileDiff={fileDiff}
            style={MEMORY_DIFF_STYLE}
            options={{
              themeType,
              onPostRender: waitForRender ? onPostRender : undefined,
              diffStyle: 'unified',
              diffIndicators: 'bars',
              disableFileHeader: true,
              hunkSeparators: 'line-info',
              lineDiffType: 'word-alt',
              overflow: wordWrap ? 'wrap' : 'scroll',
              stickyHeader: false,
            }}
          />
        </div>
      )}
    </div>
  )
}
