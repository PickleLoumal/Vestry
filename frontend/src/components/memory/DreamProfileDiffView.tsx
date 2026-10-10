import { toastIcons } from '@/components/ui/toast-icons'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
  VestrySelectionMenuSeparator,
} from '@/components/ui/vestry-selection-menu'
import type {
  DreamProfileComparisonResponse,
  DreamProfileSnapshotResponse,
} from '@/shared/api/generated/model'
import {
  BookPlusIcon,
  Cancel01Icon,
  Copy01Icon,
  File01Icon,
  LayoutTwoColumnIcon,
  LayoutTwoRowIcon,
  MoreHorizontalIcon,
  RefreshIcon,
  TextIndentIcon,
  TextWrapIcon,
  ViewOffIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { type FileContents, parseDiffFromFile } from '@pierre/diffs'
import { MultiFileDiff, WorkerPoolContextProvider, useWorkerPool } from '@pierre/diffs/react'
import type { WorkerInitializationRenderOptions, WorkerPoolOptions } from '@pierre/diffs/worker'
import DiffWorker from '@pierre/diffs/worker/worker.js?worker'
import { formatDistanceToNow, parseISO } from 'date-fns'
import { type CSSProperties, type ReactNode, memo, useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'
import { useTheme } from 'next-themes'

interface DreamProfileDiffViewProps {
  comparison: DreamProfileComparisonResponse
  isRefreshing?: boolean
  onClose: () => void
  onPresented?: (revisionId: string) => void
  onRefresh?: () => void
}

type DiffsStyle = CSSProperties & Record<`--diffs-${string}`, string>
type DiffStyle = 'split' | 'unified'

const DIFF_STYLE: DiffsStyle = {
  '--diffs-font-size': '12px',
  '--diffs-line-height': '24px',
  '--diffs-font-family': '"SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace',
  '--diffs-light-bg': '#ffffff',
  '--diffs-light': '#27272a',
  '--diffs-light-addition-color': '#01A240',
  '--diffs-light-deletion-color': '#E02E2A',
}

const TOOLBAR_TOOLTIP_CLASS_NAME =
  'mb-0.5 rounded-lg border border-border/80 bg-background px-2.5 py-1.5 text-[12px] font-normal leading-none text-foreground shadow-[0_6px_18px_-10px_rgba(0,0,0,calc(0.24*var(--shadow-strength))),0_1px_5px_-3px_rgba(0,0,0,calc(0.16*var(--shadow-strength)))]'

const DREAM_DIFF_WORKER_POOL_OPTIONS: WorkerPoolOptions = {
  workerFactory: () => new DiffWorker(),
  poolSize: 1,
}

const DREAM_DIFF_HIGHLIGHTER_OPTIONS: WorkerInitializationRenderOptions = {
  langs: ['markdown'],
  lineDiffType: 'word-alt',
}

function snapshotDocument(snapshot: DreamProfileSnapshotResponse): string {
  const title = snapshot.title.trim()
  const body = snapshot.content_markdown.replace(/\r\n/g, '\n').trim()
  return [`# ${title}`, body].filter(Boolean).join('\n\n').concat('\n')
}

function revisionLabel(snapshot: DreamProfileSnapshotResponse): string {
  return snapshot.revision_no > 0 ? `Revision ${snapshot.revision_no}` : 'Initial profile'
}

function updatedLabel(value?: string | null): string | null {
  if (!value) return null
  const parsed = parseISO(value)
  if (Number.isNaN(parsed.getTime())) return null
  return `Updated ${formatDistanceToNow(parsed, { addSuffix: true })}`
}

function countChangedLines(oldFile: FileContents, newFile: FileContents) {
  const fileDiff = parseDiffFromFile(oldFile, newFile)
  return fileDiff.hunks.reduce(
    (total, hunk) => ({
      additions: total.additions + hunk.additionLines,
      deletions: total.deletions + hunk.deletionLines,
    }),
    { additions: 0, deletions: 0 }
  )
}

function useResponsiveDiffStyle(): [DiffStyle, (value: DiffStyle) => void] {
  const [diffStyle, setDiffStyle] = useState<DiffStyle>('split')

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined
    const query = window.matchMedia('(max-width: 860px)')
    const update = () => setDiffStyle(query.matches ? 'unified' : 'split')
    update()
    query.addEventListener('change', update)
    return () => query.removeEventListener('change', update)
  }, [])

  return [diffStyle, setDiffStyle]
}

function ToolbarButton({
  label,
  pressed,
  onClick,
  children,
}: {
  label: string
  pressed?: boolean
  onClick: () => void
  children: ReactNode
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label={label}
          aria-pressed={pressed}
          onClick={onClick}
          className="text-muted-foreground hover:text-foreground aria-pressed:bg-muted aria-pressed:text-foreground"
        >
          {children}
        </Button>
      </TooltipTrigger>
      <TooltipContent side="top" className={TOOLBAR_TOOLTIP_CLASS_NAME}>
        {label}
      </TooltipContent>
    </Tooltip>
  )
}

function DiffOptionsMenu({
  expandUnchanged,
  ignoreWhitespace,
  isRefreshing,
  onRefresh,
  onToggleExpandUnchanged,
  onToggleIgnoreWhitespace,
  onToggleWordDiffs,
  onToggleWordWrap,
  wordDiffs,
  wordWrap,
}: {
  expandUnchanged: boolean
  ignoreWhitespace: boolean
  isRefreshing: boolean
  onRefresh?: () => void
  onToggleExpandUnchanged: () => void
  onToggleIgnoreWhitespace: () => void
  onToggleWordDiffs: () => void
  onToggleWordWrap: () => void
  wordDiffs: boolean
  wordWrap: boolean
}) {
  return (
    <Popover>
      <Tooltip>
        <TooltipTrigger asChild>
          <PopoverTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label="Dream diff options"
              className="text-muted-foreground hover:text-foreground data-[state=open]:bg-muted data-[state=open]:text-foreground"
            >
              <HugeiconsIcon icon={MoreHorizontalIcon} size={16} strokeWidth={1.7} aria-hidden />
            </Button>
          </PopoverTrigger>
        </TooltipTrigger>
        <TooltipContent side="top" className={TOOLBAR_TOOLTIP_CLASS_NAME}>
          Diff options
        </TooltipContent>
      </Tooltip>
      <VestrySelectionMenuContent align="end" sideOffset={7} className="w-56 pt-1 pb-1">
        <VestrySelectionMenuOption
          label="Refresh"
          selected={false}
          showCheck={false}
          disabled={!onRefresh || isRefreshing}
          className="disabled:pointer-events-none disabled:text-disabled"
          icon={
            <HugeiconsIcon
              icon={RefreshIcon}
              size={14}
              strokeWidth={1.7}
              className={isRefreshing ? 'animate-spin' : undefined}
              aria-hidden
            />
          }
          onSelect={() => onRefresh?.()}
        />
        <VestrySelectionMenuOption
          label="Word wrap"
          selected={wordWrap}
          icon={<HugeiconsIcon icon={TextWrapIcon} size={14} strokeWidth={1.7} aria-hidden />}
          onSelect={onToggleWordWrap}
        />
        <VestrySelectionMenuSeparator />
        <VestrySelectionMenuOption
          label="Full document context"
          selected={expandUnchanged}
          icon={<HugeiconsIcon icon={File01Icon} size={14} strokeWidth={1.7} aria-hidden />}
          onSelect={onToggleExpandUnchanged}
        />
        <VestrySelectionMenuOption
          label="Word-level diffs"
          selected={wordDiffs}
          icon={<HugeiconsIcon icon={TextIndentIcon} size={14} strokeWidth={1.7} aria-hidden />}
          onSelect={onToggleWordDiffs}
        />
        <VestrySelectionMenuOption
          label="Ignore whitespace"
          selected={ignoreWhitespace}
          icon={<HugeiconsIcon icon={ViewOffIcon} size={14} strokeWidth={1.7} aria-hidden />}
          onSelect={onToggleIgnoreWhitespace}
        />
      </VestrySelectionMenuContent>
    </Popover>
  )
}

function DreamDiffRenderer({
  diffStyle,
  expandUnchanged,
  ignoreWhitespace,
  newFile,
  oldFile,
  wordDiffs,
  wordWrap,
}: {
  diffStyle: DiffStyle
  expandUnchanged: boolean
  ignoreWhitespace: boolean
  newFile: FileContents
  oldFile: FileContents
  wordDiffs: boolean
  wordWrap: boolean
}) {
  const workerPool = useWorkerPool()
  const { resolvedTheme } = useTheme()

  useEffect(() => {
    void workerPool
      ?.setRenderOptions({ lineDiffType: wordDiffs ? 'word-alt' : 'none' })
      .catch((error: unknown) => {
        console.warn('Unable to update Dream diff worker render options.', error)
      })
  }, [wordDiffs, workerPool])

  return (
    <MultiFileDiff
      oldFile={oldFile}
      newFile={newFile}
      options={{
        themeType: resolvedTheme === 'dark' ? 'dark' : 'light',
        diffIndicators: 'bars',
        diffStyle,
        disableFileHeader: true,
        expandUnchanged,
        hunkSeparators: 'line-info',
        lineDiffType: wordDiffs ? 'word-alt' : 'none',
        overflow: wordWrap ? 'wrap' : 'scroll',
        parseDiffOptions: { ignoreWhitespace },
        stickyHeader: false,
      }}
      style={DIFF_STYLE}
    />
  )
}

const DreamDiffContent = memo(function DreamDiffContent({
  diffStyle,
  expandUnchanged,
  ignoreWhitespace,
  newFile,
  oldFile,
  unchanged,
  wordDiffs,
  wordWrap,
}: {
  diffStyle: DiffStyle
  expandUnchanged: boolean
  ignoreWhitespace: boolean
  newFile: FileContents
  oldFile: FileContents
  unchanged: boolean
  wordDiffs: boolean
  wordWrap: boolean
}) {
  if (unchanged) {
    return (
      <div className="flex flex-1 items-center justify-center p-8 text-sm text-muted-foreground">
        This revision did not change the profile document.
      </div>
    )
  }

  return (
    <div className="min-h-0 flex-1 overflow-auto bg-background" data-testid="dream-diff-scrollport">
      <WorkerPoolContextProvider
        poolOptions={DREAM_DIFF_WORKER_POOL_OPTIONS}
        highlighterOptions={DREAM_DIFF_HIGHLIGHTER_OPTIONS}
      >
        <DreamDiffRenderer
          diffStyle={diffStyle}
          expandUnchanged={expandUnchanged}
          ignoreWhitespace={ignoreWhitespace}
          newFile={newFile}
          oldFile={oldFile}
          wordDiffs={wordDiffs}
          wordWrap={wordWrap}
        />
      </WorkerPoolContextProvider>
    </div>
  )
})

export function DreamProfileDiffView({
  comparison,
  isRefreshing = false,
  onClose,
  onPresented,
  onRefresh,
}: DreamProfileDiffViewProps) {
  const [diffStyle, setDiffStyle] = useResponsiveDiffStyle()
  const [expandUnchanged, setExpandUnchanged] = useState(false)
  const [ignoreWhitespace, setIgnoreWhitespace] = useState(false)
  const [wordDiffs, setWordDiffs] = useState(true)
  const [wordWrap, setWordWrap] = useState(true)
  const beforeDocument = useMemo(() => snapshotDocument(comparison.base), [comparison.base])
  const afterDocument = useMemo(() => snapshotDocument(comparison.head), [comparison.head])
  const oldFile = useMemo<FileContents>(
    () => ({
      name: 'dream-profile.md',
      contents: beforeDocument,
      lang: 'markdown',
      cacheKey: `dream-profile:${comparison.base.revision_id ?? 'initial'}`,
    }),
    [beforeDocument, comparison.base.revision_id]
  )
  const newFile = useMemo<FileContents>(
    () => ({
      name: 'dream-profile.md',
      contents: afterDocument,
      lang: 'markdown',
      cacheKey: `dream-profile:${comparison.head.revision_id ?? comparison.head.revision_no}`,
    }),
    [afterDocument, comparison.head.revision_id, comparison.head.revision_no]
  )
  const changedLines = useMemo(() => countChangedLines(oldFile, newFile), [newFile, oldFile])
  const updated = updatedLabel(comparison.head.created_at)
  const unchanged = changedLines.additions === 0 && changedLines.deletions === 0

  useEffect(() => {
    if (comparison.head.revision_id) onPresented?.(comparison.head.revision_id)
  }, [comparison.head.revision_id, onPresented])

  const copyComparison = async () => {
    const text = [
      `Dream · ${revisionLabel(comparison.base)} → ${revisionLabel(comparison.head)}`,
      `+${changedLines.additions} -${changedLines.deletions}`,
      '',
      '--- Before',
      beforeDocument,
      '+++ Current',
      afterDocument,
    ].join('\n')
    try {
      await navigator.clipboard.writeText(text)
      toast.success('Dream comparison copied', { icon: toastIcons.copy })
    } catch {
      toast.error('Unable to copy Dream comparison')
    }
  }

  return (
    <section
      className="flex h-full min-h-0 w-full flex-col bg-background"
      data-testid="dream-profile-diff-view"
    >
      <header className="shrink-0">
        <div className="flex h-10 items-center px-3">
          <div
            className="flex h-7 shrink-0 items-center gap-1.5 rounded-[10px] bg-muted px-2 text-[13px] font-medium text-foreground"
            data-testid="dream-review-tab"
          >
            <HugeiconsIcon icon={BookPlusIcon} size={14} strokeWidth={1.7} aria-hidden />
            <span>Review</span>
            <button
              type="button"
              aria-label="Close Dream changes"
              onClick={onClose}
              className="ml-0.5 flex size-5 items-center justify-center rounded-[5px] text-muted-foreground transition-colors hover:bg-surface-pressed/70 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
            >
              <HugeiconsIcon icon={Cancel01Icon} size={13} strokeWidth={1.7} aria-hidden />
            </button>
          </div>
        </div>

        <div className="flex h-12 items-center justify-between gap-4 border-b border-border/80 px-4">
          <div className="flex min-w-0 items-baseline gap-2.5">
            <span className="shrink-0 text-[13px] font-medium text-foreground">Dream</span>
            <span
              className="text-sm tabular-nums text-emerald-ink"
              data-testid="dream-diff-additions"
            >
              +{changedLines.additions}
            </span>
            <span className="text-sm tabular-nums text-red-ink" data-testid="dream-diff-deletions">
              −{changedLines.deletions}
            </span>
            <span className="truncate text-[11px] text-subtle">
              {revisionLabel(comparison.base)} → {revisionLabel(comparison.head)}
              {updated ? ` · ${updated}` : ''}
            </span>
          </div>

          <div className="flex shrink-0 items-center gap-0.5">
            <DiffOptionsMenu
              expandUnchanged={expandUnchanged}
              ignoreWhitespace={ignoreWhitespace}
              isRefreshing={isRefreshing}
              onRefresh={onRefresh}
              onToggleExpandUnchanged={() => setExpandUnchanged((value) => !value)}
              onToggleIgnoreWhitespace={() => setIgnoreWhitespace((value) => !value)}
              onToggleWordDiffs={() => setWordDiffs((value) => !value)}
              onToggleWordWrap={() => setWordWrap((value) => !value)}
              wordDiffs={wordDiffs}
              wordWrap={wordWrap}
            />

            <ToolbarButton label="Copy Dream comparison" onClick={() => void copyComparison()}>
              <HugeiconsIcon icon={Copy01Icon} size={16} strokeWidth={1.7} aria-hidden />
            </ToolbarButton>
            <ToolbarButton
              label={diffStyle === 'split' ? 'Switch to unified diff' : 'Switch to split diff'}
              pressed={diffStyle === 'split'}
              onClick={() => setDiffStyle(diffStyle === 'split' ? 'unified' : 'split')}
            >
              <HugeiconsIcon
                icon={diffStyle === 'split' ? LayoutTwoColumnIcon : LayoutTwoRowIcon}
                size={16}
                strokeWidth={1.7}
                aria-hidden
              />
            </ToolbarButton>
          </div>
        </div>
      </header>

      <div className="flex min-h-0 flex-1 flex-col">
        <DreamDiffContent
          diffStyle={diffStyle}
          expandUnchanged={expandUnchanged}
          ignoreWhitespace={ignoreWhitespace}
          newFile={newFile}
          oldFile={oldFile}
          unchanged={unchanged}
          wordDiffs={wordDiffs}
          wordWrap={wordWrap}
        />
      </div>
    </section>
  )
}
