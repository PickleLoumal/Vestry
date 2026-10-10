import { VestryThinkingLogo } from '@/components/brand/VestryThinkingLogo'
import { cn } from '@/lib/utils'
import {
  AlertCircleIcon,
  CheckmarkCircle02Icon,
  Clock03Icon,
  Upload02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon, type IconSvgElement } from '@hugeicons/react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import type { CsvImportEntitySetup, CsvImportStatus } from './types'

const JOURNEY_STAGES = [
  'Upload',
  'Analyze',
  'Mapping',
  'Accounts',
  'Categories',
  'Review',
  'Import',
] as const
const ENTER_EASE = [0.23, 1, 0.32, 1] as const
const EXIT_EASE = [0.4, 0, 1, 1] as const
const ACCENT = 'var(--selection-accent)'

type JourneyStage = (typeof JOURNEY_STAGES)[number]
type JourneyStageState = 'completed' | 'current' | 'upcoming'

interface StatusCopy {
  title: string
  detail: string
  icon?: IconSvgElement
  tone: 'neutral' | 'attention' | 'danger' | 'success'
}

function reviewStage(entitySetup?: CsvImportEntitySetup | null): JourneyStage {
  if (!entitySetup?.mapping_confirmed_at) return 'Mapping'
  if (!entitySetup?.accounts_confirmed_at) return 'Accounts'
  if (!entitySetup?.categories_confirmed_at) return 'Categories'
  return 'Review'
}

function stageForStatus(
  status: CsvImportStatus,
  entitySetup?: CsvImportEntitySetup | null
): JourneyStage {
  switch (status) {
    case 'uploaded':
      return 'Upload'
    case 'queued':
    case 'parsing':
    case 'analyzing':
      return 'Analyze'
    case 'needs_input':
    case 'ready':
    case 'failed':
      return reviewStage(entitySetup)
    case 'committing':
    case 'committed':
      return 'Import'
  }
}

function copyForStatus(status: CsvImportStatus, stage: JourneyStage): StatusCopy {
  switch (status) {
    case 'uploaded':
      return {
        title: 'Uploaded',
        detail: 'The file is ready for analysis.',
        icon: Upload02Icon,
        tone: 'neutral',
      }
    case 'queued':
      return {
        title: 'Queued for analysis',
        detail: 'Upload complete. Vestry is preparing to analyze the transactions.',
        tone: 'neutral',
      }
    case 'parsing':
      return {
        title: 'Reading transactions',
        detail: 'Vestry is reading the CSV and identifying transaction rows.',
        tone: 'neutral',
      }
    case 'analyzing':
      return {
        title: 'Matching your ledger',
        detail: 'Vestry is matching transactions, accounts, categories, and duplicates.',
        tone: 'neutral',
      }
    case 'needs_input':
    case 'ready': {
      if (stage === 'Mapping') {
        return {
          title: 'Confirm column mapping',
          detail: 'Check what each CSV column means before setting up accounts and categories.',
          icon: AlertCircleIcon,
          tone: 'attention',
        }
      }
      if (stage === 'Accounts') {
        return {
          title: 'Confirm accounts',
          detail: 'Check the detected accounts before they are created in your ledger.',
          icon: AlertCircleIcon,
          tone: 'attention',
        }
      }
      if (stage === 'Categories') {
        return {
          title: 'Confirm categories',
          detail: 'Set up the category tree these transactions will use.',
          icon: AlertCircleIcon,
          tone: 'attention',
        }
      }
      if (status === 'needs_input') {
        return {
          title: 'Needs input',
          detail: 'Review the unresolved rows before importing.',
          icon: AlertCircleIcon,
          tone: 'attention',
        }
      }
      return {
        title: 'Ready to import',
        detail: 'Review the included transactions before they are added to your ledger.',
        icon: CheckmarkCircle02Icon,
        tone: 'success',
      }
    }
    case 'failed':
      return {
        title: 'Import failed',
        detail: 'Something interrupted this import. You can retry it safely.',
        icon: AlertCircleIcon,
        tone: 'danger',
      }
    case 'committing':
      return {
        title: 'Posting to ledger',
        detail: 'The approved transactions are being added to your ledger.',
        icon: Clock03Icon,
        tone: 'neutral',
      }
    case 'committed':
      return {
        title: 'Imported',
        detail: 'The approved transactions are now in your ledger.',
        icon: CheckmarkCircle02Icon,
        tone: 'success',
      }
  }
}

function stateForIndex(index: number, currentIndex: number): JourneyStageState {
  if (index < currentIndex) return 'completed'
  if (index === currentIndex) return 'current'
  return 'upcoming'
}

function isAnalyzing(status: CsvImportStatus): boolean {
  return status === 'queued' || status === 'parsing' || status === 'analyzing'
}

const TONE_CLASS: Record<StatusCopy['tone'], string> = {
  neutral: 'text-muted-foreground',
  attention: 'text-amber-ink',
  danger: 'text-red-ink',
  success: 'text-yellow-ink',
}

/** Fake CSV row widths — reads as a statement being scanned, not a spinner. */
const SCAN_ROWS: ReadonlyArray<readonly number[]> = [
  [42, 18, 28],
  [28, 36, 20],
  [50, 14, 24],
  [22, 40, 26],
  [36, 22, 30],
]

interface LedgerScanProps {
  status: CsvImportStatus
  reduceMotion: boolean
}

function LedgerScan({ status, reduceMotion }: LedgerScanProps) {
  const phase =
    status === 'parsing' ? 1 : status === 'analyzing' ? 2 : 0

  return (
    <div
      className="relative overflow-hidden rounded-[14px] border border-border/90 bg-[linear-gradient(180deg,var(--surface-soft)_0%,var(--background)_48%,var(--import-scan-end)_100%)] px-4 py-3.5"
      data-csv-ledger-scan
      data-scan-phase={status}
    >
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 opacity-[0.35]"
        style={{
          backgroundImage:
            'radial-gradient(circle at 1px 1px, color-mix(in srgb, var(--foreground) 8%, transparent) 1px, transparent 0)',
          backgroundSize: '12px 12px',
        }}
      />

      <div className="relative flex items-center gap-3">
        <div className="relative flex size-10 shrink-0 items-center justify-center rounded-full bg-background shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.06),0_8px_20px_-12px_rgba(80,75,4,0.45)]">
          <VestryThinkingLogo
            className="size-5 max-w-none text-subtle"
            ariaLabel="Analyzing CSV import"
          />
          {!reduceMotion ? (
            <motion.span
              className="absolute inset-0 rounded-full border border-selection-accent/[0.35]"
              animate={{ scale: [1, 1.18, 1], opacity: [0.55, 0, 0.55] }}
              transition={{ duration: 1.8, ease: ENTER_EASE, repeat: Infinity }}
            />
          ) : null}
        </div>

        <div className="relative min-h-[52px] min-w-0 flex-1 overflow-hidden rounded-[10px] bg-background/80 shadow-[inset_0_0_0_1px_rgb(var(--surface-edge-rgb)/0.04)]">
          <div className="flex flex-col gap-1.5 px-3 py-2.5">
            {SCAN_ROWS.map((segments, rowIndex) => (
              <div key={rowIndex} className="flex items-center gap-1.5">
                {segments.map((width, segmentIndex) => (
                  <motion.span
                    key={`${rowIndex}-${segmentIndex}`}
                    className="vestry-import-scan-segment h-1.5 rounded-full bg-surface-pressed/90"
                    data-accent={phase >= 1 && segmentIndex === 0}
                    style={{
                      width: `${width}%`,
                      animation: reduceMotion
                        ? 'none'
                        : `vestry-import-scan-color 1.6s cubic-bezier(${ENTER_EASE.join(',')}) ${rowIndex * 0.12 + segmentIndex * 0.05}s infinite`,
                    }}
                    animate={
                      reduceMotion
                        ? undefined
                        : {
                            opacity: [0.35, 0.9, 0.35],
                          }
                    }
                    transition={{
                      duration: 1.6,
                      ease: ENTER_EASE,
                      repeat: Infinity,
                      delay: rowIndex * 0.12 + segmentIndex * 0.05,
                    }}
                  />
                ))}
              </div>
            ))}
          </div>

          {!reduceMotion ? (
            <motion.div
              aria-hidden
              className="pointer-events-none absolute inset-y-0 w-10"
              style={{
                background:
                  'linear-gradient(90deg, transparent 0%, color-mix(in srgb, var(--selection-accent) 8%, transparent) 35%, color-mix(in srgb, var(--selection-accent) 22%, transparent) 50%, color-mix(in srgb, var(--selection-accent) 8%, transparent) 65%, transparent 100%)',
              }}
              initial={{ left: '-15%' }}
              animate={{ left: ['-15%', '105%'] }}
              transition={{
                duration: status === 'analyzing' ? 1.55 : 2.1,
                ease: 'linear',
                repeat: Infinity,
                repeatDelay: 0.35,
              }}
            />
          ) : (
            <div
              aria-hidden
              className="pointer-events-none absolute inset-y-0 left-1/3 w-10 bg-[linear-gradient(90deg,transparent,color-mix(in_srgb,var(--selection-accent)_12%,transparent),transparent)]"
            />
          )}
        </div>
      </div>
    </div>
  )
}

interface JourneyMarkerProps {
  state: JourneyStageState
  status: CsvImportStatus
  reduceMotion: boolean
  analyzing: boolean
}

function JourneyMarker({ state, status, reduceMotion, analyzing }: JourneyMarkerProps) {
  const terminalSuccess = status === 'committed' && state === 'current'
  const terminalFailure = status === 'failed' && state === 'current'
  const currentInProgress = state === 'current' && !terminalSuccess && !terminalFailure

  return (
    <span className="relative flex size-4 items-center justify-center" aria-hidden>
      {currentInProgress && analyzing && !reduceMotion ? (
        <motion.span
          className="absolute inset-[-3px] rounded-full border border-selection-accent/[0.35]"
          animate={{ scale: [1, 1.35], opacity: [0.5, 0] }}
          transition={{ duration: 1.4, ease: ENTER_EASE, repeat: Infinity }}
        />
      ) : null}
      <span
        className={cn(
          'relative flex size-2.5 items-center justify-center rounded-full border transition-colors duration-200',
          state === 'completed' && 'border-selection-accent bg-selection-accent',
          currentInProgress && 'border-selection-accent bg-background shadow-[0_0_0_3px_color-mix(in_srgb,var(--selection-accent)_8%,transparent)]',
          state === 'upcoming' && 'border-border-strong bg-background',
          terminalSuccess && 'border-selection-accent bg-selection-accent',
          terminalFailure && 'border-red-500 bg-red-500'
        )}
      >
        {currentInProgress ? (
          <motion.span
            className="size-1 rounded-full bg-selection-accent"
            animate={reduceMotion ? undefined : { scale: [0.85, 1.15, 0.85] }}
            transition={{ duration: 1.2, ease: ENTER_EASE, repeat: Infinity }}
          />
        ) : null}
      </span>
    </span>
  )
}

interface JourneyConnectorProps {
  visible: boolean
  completed: boolean
  active: boolean
  reduceMotion: boolean
}

function JourneyConnector({
  visible,
  completed,
  active,
  reduceMotion,
}: JourneyConnectorProps) {
  if (!visible) return null

  return (
    <span className="relative mx-1 h-[2px] min-w-3 flex-1 overflow-hidden rounded-full bg-surface-pressed/90" aria-hidden>
      <motion.span
        className="absolute inset-0 origin-left rounded-full"
        style={{ backgroundColor: ACCENT }}
        initial={false}
        animate={{ scaleX: completed ? 1 : active && !reduceMotion ? [0.15, 0.55, 0.15] : 0 }}
        transition={
          completed
            ? { duration: reduceMotion ? 0 : 0.28, ease: ENTER_EASE }
            : active && !reduceMotion
              ? { duration: 1.6, ease: ENTER_EASE, repeat: Infinity }
              : { duration: 0.2 }
        }
        data-connector-state={completed ? 'completed' : active ? 'active' : 'pending'}
      />
    </span>
  )
}

interface JourneyStepProps {
  stage: JourneyStage
  index: number
  currentIndex: number
  status: CsvImportStatus
  reduceMotion: boolean
  analyzing: boolean
}

function JourneyStep({
  stage,
  index,
  currentIndex,
  status,
  reduceMotion,
  analyzing,
}: JourneyStepProps) {
  const state = stateForIndex(index, currentIndex)
  const hasConnector = index < JOURNEY_STAGES.length - 1

  return (
    <li
      className={cn('flex min-w-0 items-center', hasConnector ? 'flex-1' : 'flex-none')}
      data-stage={stage.toLowerCase()}
      data-stage-state={state}
      aria-current={state === 'current' ? 'step' : undefined}
      aria-label={stage}
    >
      <JourneyMarker
        state={state}
        status={status}
        reduceMotion={reduceMotion}
        analyzing={analyzing}
      />
      <JourneyConnector
        visible={hasConnector}
        completed={index < currentIndex}
        active={index === currentIndex}
        reduceMotion={reduceMotion}
      />
    </li>
  )
}

export interface CsvImportJourneyProps {
  status: CsvImportStatus
  entitySetup?: CsvImportEntitySetup | null
  className?: string
  showStatusCopy?: boolean
}

export function CsvImportJourney({
  status,
  entitySetup,
  className,
  showStatusCopy = true,
}: CsvImportJourneyProps) {
  const reduceMotion = useReducedMotion() ?? false
  const stage = stageForStatus(status, entitySetup)
  const currentIndex = JOURNEY_STAGES.indexOf(stage)
  const statusCopy = copyForStatus(status, stage)
  const analyzing = isAnalyzing(status)

  return (
    <section className={cn('space-y-3', className)} aria-label="CSV import journey">
      <AnimatePresence mode="wait" initial={false}>
        {analyzing ? (
          <motion.div
            key="ledger-scan"
            initial={{ opacity: 0, y: reduceMotion ? 0 : 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: reduceMotion ? 0 : -4 }}
            transition={{ duration: reduceMotion ? 0.12 : 0.28, ease: ENTER_EASE }}
          >
            <LedgerScan status={status} reduceMotion={reduceMotion} />
          </motion.div>
        ) : null}
      </AnimatePresence>

      <ol className="flex w-full items-center" aria-label="CSV import progress">
        {JOURNEY_STAGES.map((journeyStage, index) => (
          <JourneyStep
            key={journeyStage}
            stage={journeyStage}
            index={index}
            currentIndex={currentIndex}
            status={status}
            reduceMotion={reduceMotion}
            analyzing={analyzing}
          />
        ))}
      </ol>

      {showStatusCopy ? (
        <div className="min-h-9" aria-live="polite" aria-atomic="true">
          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={`${status}:${stage}`}
              initial={{ opacity: 0, y: reduceMotion ? 0 : 4 }}
              animate={{
                opacity: 1,
                y: 0,
                transition: { duration: reduceMotion ? 0.12 : 0.18, ease: ENTER_EASE },
              }}
              exit={{
                opacity: 0,
                y: reduceMotion ? 0 : -4,
                transition: { duration: 0.12, ease: reduceMotion ? ENTER_EASE : EXIT_EASE },
              }}
              className="flex items-start gap-2"
            >
              {!analyzing ? (
                <span
                  className={cn(
                    'mt-px flex size-4 shrink-0 items-center justify-center',
                    TONE_CLASS[statusCopy.tone]
                  )}
                >
                  {statusCopy.icon ? (
                    <HugeiconsIcon icon={statusCopy.icon} size={14} strokeWidth={1.7} aria-hidden />
                  ) : null}
                </span>
              ) : null}
              <div className="min-w-0">
                <p className="text-[11px] font-medium leading-4 text-strong">
                  {statusCopy.title}
                </p>
                <p className="mt-0.5 text-[10px] leading-4 text-muted-foreground">{statusCopy.detail}</p>
              </div>
            </motion.div>
          </AnimatePresence>
        </div>
      ) : null}
    </section>
  )
}
