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
import type { CsvImportStatus } from './types'

const JOURNEY_STAGES = ['Upload', 'Analyze', 'Review', 'Import'] as const
const ENTER_EASE = [0.2, 0, 0, 1] as const
const EXIT_EASE = [0.4, 0, 1, 1] as const

type JourneyStage = (typeof JOURNEY_STAGES)[number]
type JourneyStageState = 'completed' | 'current' | 'upcoming'

interface StatusCopy {
  title: string
  detail: string
  icon?: IconSvgElement
  tone: 'neutral' | 'attention' | 'danger' | 'success'
}

function stageForStatus(status: CsvImportStatus): JourneyStage {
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
      return 'Review'
    case 'committing':
    case 'committed':
      return 'Import'
  }
}

function copyForStatus(status: CsvImportStatus): StatusCopy {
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
      return {
        title: 'Needs input',
        detail: 'Review the unresolved rows before importing.',
        icon: AlertCircleIcon,
        tone: 'attention',
      }
    case 'ready':
      return {
        title: 'Ready to import',
        detail: 'Review the included transactions before they are added to your ledger.',
        icon: CheckmarkCircle02Icon,
        tone: 'success',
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
  neutral: 'text-zinc-500',
  attention: 'text-amber-700',
  danger: 'text-red-600',
  success: 'text-[#504B04]',
}

interface JourneyStepProps {
  stage: JourneyStage
  index: number
  currentIndex: number
  status: CsvImportStatus
  reduceMotion: boolean
}

interface JourneyMarkerProps {
  state: JourneyStageState
  status: CsvImportStatus
}

function JourneyMarker({ state, status }: JourneyMarkerProps) {
  const terminalSuccess = status === 'committed' && state === 'current'
  const terminalFailure = status === 'failed' && state === 'current'
  const currentInProgress = state === 'current' && !terminalSuccess && !terminalFailure

  return (
    <span
      className={cn(
        'flex size-3 items-center justify-center rounded-full border',
        state === 'completed' && 'border-[#504B04] bg-[#504B04]',
        currentInProgress && 'border-[#504B04] bg-white',
        state === 'upcoming' && 'border-zinc-300 bg-white',
        terminalSuccess && 'border-[#504B04] bg-[#504B04]',
        terminalFailure && 'border-red-500 bg-red-500'
      )}
      aria-hidden
    >
      {currentInProgress ? <span className="size-1 rounded-full bg-[#504B04]" /> : null}
    </span>
  )
}

interface JourneyLabelProps {
  stage: JourneyStage
  state: JourneyStageState
  status: CsvImportStatus
}

function JourneyLabel({ stage, state, status }: JourneyLabelProps) {
  const terminalFailure = status === 'failed' && state === 'current'

  return (
    <span
      className={cn(
        'mt-1.5 text-[10px] leading-4',
        state === 'upcoming' ? 'text-zinc-400' : 'font-medium text-zinc-700',
        terminalFailure && 'text-red-700'
      )}
    >
      {stage}
    </span>
  )
}

interface JourneyConnectorProps {
  visible: boolean
  completed: boolean
  reduceMotion: boolean
}

function JourneyConnector({ visible, completed, reduceMotion }: JourneyConnectorProps) {
  if (!visible) return null

  return (
    <span className="relative mt-[5px] h-px min-w-4 flex-1 overflow-hidden bg-zinc-200" aria-hidden>
      <motion.span
        className="absolute inset-0 origin-left bg-[#504B04]"
        initial={false}
        animate={{ scaleX: completed ? 1 : 0 }}
        transition={{ duration: reduceMotion ? 0 : 0.22, ease: ENTER_EASE }}
        data-connector-state={completed ? 'completed' : 'pending'}
      />
    </span>
  )
}

function JourneyStep({ stage, index, currentIndex, status, reduceMotion }: JourneyStepProps) {
  const state = stateForIndex(index, currentIndex)
  const hasConnector = index < JOURNEY_STAGES.length - 1

  return (
    <li
      className={cn('flex min-w-0', hasConnector ? 'flex-1' : 'flex-none')}
      data-stage={stage.toLowerCase()}
      data-stage-state={state}
      aria-current={state === 'current' ? 'step' : undefined}
    >
      <div className="flex w-14 shrink-0 flex-col items-center sm:w-16">
        <JourneyMarker state={state} status={status} />
        <JourneyLabel stage={stage} state={state} status={status} />
      </div>

      <JourneyConnector
        visible={hasConnector}
        completed={index < currentIndex}
        reduceMotion={reduceMotion}
      />
    </li>
  )
}

export interface CsvImportJourneyProps {
  status: CsvImportStatus
  className?: string
  showStatusCopy?: boolean
}

export function CsvImportJourney({
  status,
  className,
  showStatusCopy = true,
}: CsvImportJourneyProps) {
  const reduceMotion = useReducedMotion() ?? false
  const currentIndex = JOURNEY_STAGES.indexOf(stageForStatus(status))
  const statusCopy = copyForStatus(status)

  return (
    <section className={cn('space-y-3', className)} aria-label="CSV import journey">
      <ol className="flex w-full" aria-label="CSV import progress">
        {JOURNEY_STAGES.map((stage, index) => (
          <JourneyStep
            key={stage}
            stage={stage}
            index={index}
            currentIndex={currentIndex}
            status={status}
            reduceMotion={reduceMotion}
          />
        ))}
      </ol>

      {showStatusCopy ? (
        <div className="min-h-9" aria-live="polite" aria-atomic="true">
          <AnimatePresence mode="wait" initial={false}>
            <motion.div
              key={status}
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
              <span
                className={cn(
                  'mt-px flex size-4 shrink-0 items-center justify-center',
                  TONE_CLASS[statusCopy.tone]
                )}
              >
                {isAnalyzing(status) ? (
                  <VestryThinkingLogo
                    className="size-[18px] max-w-none shrink-0 text-zinc-300"
                    ariaLabel="Analyzing CSV import"
                  />
                ) : statusCopy.icon ? (
                  <HugeiconsIcon icon={statusCopy.icon} size={14} strokeWidth={1.7} aria-hidden />
                ) : null}
              </span>
              <div className="min-w-0">
                <p className="text-[11px] font-medium leading-4 text-zinc-800">
                  {statusCopy.title}
                </p>
                <p className="mt-0.5 text-[10px] leading-4 text-zinc-500">{statusCopy.detail}</p>
              </div>
            </motion.div>
          </AnimatePresence>
        </div>
      ) : null}
    </section>
  )
}
