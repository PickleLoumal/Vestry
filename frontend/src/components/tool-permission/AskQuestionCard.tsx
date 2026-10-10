import { Button } from '@/components/ui/Button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import { EvidenceMarkdownInline } from '@/components/widgets/AttributedAnswerRenderer'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { ChevronDown, ChevronUp, MessageCircleQuestion } from 'lucide-react'
import {
  type KeyboardEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from 'react'
import type { ToolPermissionState } from './types'

export const ASK_USER_QUESTION_TOOL_NAME = 'ask_user_question'
export const ASK_USER_QUESTION_SKIPPED_ANSWER = '__vestry_skipped__'

const OTHER_SENTINEL = '__other__'

export type AskQuestionOption = {
  label: string
  description: string
  preview?: string
}

export type AskQuestionItem = {
  questionId?: string
  question: string
  header: string
  multiSelect: boolean
  options: AskQuestionOption[]
}

function parseQuestions(args: Record<string, unknown>): AskQuestionItem[] | null {
  const raw = args.questions
  if (!Array.isArray(raw) || raw.length === 0) {
    return null
  }
  const out: AskQuestionItem[] = []
  for (const item of raw) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) {
      return null
    }
    const rec = item as Record<string, unknown>
    const questionId = typeof rec.question_id === 'string' ? rec.question_id.trim() : ''
    const question = typeof rec.question === 'string' ? rec.question.trim() : ''
    const header = typeof rec.header === 'string' ? rec.header.trim() : ''
    const multiSelect = Boolean(rec.multiSelect)
    const optsRaw = rec.options
    if (!question || !header || !Array.isArray(optsRaw) || optsRaw.length < 2) {
      return null
    }
    const options: AskQuestionOption[] = []
    for (const o of optsRaw) {
      if (!o || typeof o !== 'object' || Array.isArray(o)) {
        return null
      }
      const or = o as Record<string, unknown>
      const label = typeof or.label === 'string' ? or.label.trim() : ''
      const description = typeof or.description === 'string' ? or.description.trim() : ''
      const preview = typeof or.preview === 'string' ? or.preview : undefined
      if (!label) {
        return null
      }
      options.push({ label, description, preview })
    }
    out.push({
      ...(questionId ? { questionId } : {}),
      question,
      header,
      multiSelect,
      options,
    })
  }
  return out
}

function parseAnswerMap(args: Record<string, unknown>): Record<string, string> {
  const raw = args.answers
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    return {}
  }
  return Object.fromEntries(
    Object.entries(raw).flatMap(([key, value]) =>
      typeof value === 'string' && key.trim() ? [[key.trim(), value]] : []
    )
  )
}

const questionAnswerKey = (item: AskQuestionItem): string => item.questionId ?? item.question

const answerForQuestion = (
  answers: Record<string, string>,
  item: AskQuestionItem
): string | undefined => answers[questionAnswerKey(item)] ?? answers[item.question]

function optionLetter(index: number): string {
  if (index < 0 || index > 25) {
    return String(index + 1)
  }
  return String.fromCharCode(65 + index)
}

function OptionDescription({
  description,
  liveEvidence,
}: {
  description: string
  liveEvidence: MaterializedToolEvidence[]
}) {
  const descriptionRef = useRef<HTMLSpanElement | null>(null)
  const [isOverflowing, setIsOverflowing] = useState(false)
  const measureOverflow = useCallback(() => {
    const node = descriptionRef.current
    if (!node) return
    setIsOverflowing(node.scrollWidth > node.clientWidth)
  }, [])

  useEffect(() => {
    measureOverflow()
    const node = descriptionRef.current
    if (!node || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measureOverflow)
    observer.observe(node)
    return () => observer.disconnect()
  }, [measureOverflow])

  return (
    <Tooltip className="min-w-0 flex-1">
      <TooltipTrigger asChild>
        <span
          ref={descriptionRef}
          className={cn(
            'vestry-type-small block min-w-0 max-w-full overflow-hidden whitespace-nowrap text-[12px] text-subtle',
            isOverflowing &&
              '[mask-image:linear-gradient(to_right,#000_calc(100%_-_20px),transparent)]'
          )}
          onMouseEnter={measureOverflow}
        >
          <EvidenceMarkdownInline markdown={description} liveEvidence={liveEvidence} />
        </span>
      </TooltipTrigger>
      {isOverflowing ? (
        <TooltipContent
          side="top"
          align="end"
          className="w-max max-w-[22rem] whitespace-normal px-2.5 py-1.5 text-[12px] leading-snug text-secondary-text"
        >
          <EvidenceMarkdownInline markdown={description} liveEvidence={liveEvidence} />
        </TooltipContent>
      ) : null}
    </Tooltip>
  )
}

function OptionCaption({
  opt,
  liveEvidence,
}: {
  opt: AskQuestionOption
  liveEvidence: MaterializedToolEvidence[]
}) {
  return (
    <span className="flex min-w-0 max-w-full items-center gap-2 align-middle">
      <span className="shrink-0 text-strong">
        <EvidenceMarkdownInline markdown={opt.label} liveEvidence={liveEvidence} />
      </span>
      {opt.description ? (
        <OptionDescription description={opt.description} liveEvidence={liveEvidence} />
      ) : null}
    </span>
  )
}

/** Letter tile: unselected = gray outline + hollow; selected = filled. Inner glyph centered (line-box / font metrics). */
function OptionLetterTile({ active, letter }: { active: boolean; letter: string }) {
  return (
    <span
      className={cn(
        'vestry-type-small box-border flex h-5 w-5 shrink-0 items-center justify-center rounded-sm border text-[12px] font-semibold tabular-nums transition-colors',
        active
          ? 'border-foreground bg-inverse text-inverse-foreground'
          : 'border-border bg-transparent text-secondary-text'
      )}
      aria-hidden
    >
      <span className="block leading-none">{letter}</span>
    </span>
  )
}

/** Same width/height as the question index cell so option captions align with question text. */
function OptionLetterSlot({ children }: { children: ReactNode }) {
  return <span className="flex h-6 w-6 shrink-0 items-center justify-center">{children}</span>
}

export interface AskQuestionCardProps {
  permission: ToolPermissionState
  liveEvidence?: MaterializedToolEvidence[]
  disabled?: boolean
  className?: string
  onSubmit?: (answers: Record<string, string>) => Promise<void> | void
  onSkip?: (answers: Record<string, string>) => Promise<void> | void
  onCancel?: () => Promise<void> | void
}

export function AskQuestionCard({
  permission,
  liveEvidence = [],
  disabled,
  className,
  onSubmit,
  onSkip,
  onCancel,
}: AskQuestionCardProps) {
  const questions = useMemo(
    () => parseQuestions((permission.arguments ?? {}) as Record<string, unknown>),
    [permission.arguments]
  )
  const initialAnswers = useMemo(
    () => parseAnswerMap((permission.arguments ?? {}) as Record<string, unknown>),
    [permission.arguments]
  )
  const [activeIndex, setActiveIndex] = useState(0)
  const [selections, setSelections] = useState<Record<string, string>>({})
  const [otherText, setOtherText] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const otherCustomInputId = useId()

  useEffect(() => {
    setActiveIndex(0)
  }, [permission.callId])

  useEffect(() => {
    if (!questions?.length) {
      return
    }
    setActiveIndex((i) => Math.min(i, questions.length - 1))
  }, [questions])

  useEffect(() => {
    if (!questions?.length) {
      setSelections({})
      setOtherText({})
      return
    }

    const nextSelections: Record<string, string> = {}
    const nextOtherText: Record<string, string> = {}

    for (const item of questions) {
      const answerKey = questionAnswerKey(item)
      const rawAnswer = answerForQuestion(initialAnswers, item) ?? ''
      if (!rawAnswer) {
        continue
      }
      if (item.multiSelect) {
        nextSelections[answerKey] = rawAnswer
        continue
      }

      const matchedOption = item.options.find((opt) => opt.label === rawAnswer)
      if (matchedOption) {
        nextSelections[answerKey] = matchedOption.label
        continue
      }

      nextSelections[answerKey] = OTHER_SENTINEL
      nextOtherText[answerKey] = rawAnswer
    }

    setSelections(nextSelections)
    setOtherText(nextOtherText)
  }, [initialAnswers, questions])

  if (!questions) {
    return (
      <div
        className={cn(
          'rounded-[20px] border border-border/50 bg-background px-4 py-3 text-center text-[12px] text-muted-foreground',
          className
        )}
      >
        Invalid clarification payload.
      </div>
    )
  }

  const hasResolvedAnswers = Object.values(initialAnswers).some(
    (value) => typeof value === 'string' && value.trim().length > 0
  )
  const questionKeySet = new Set(
    questions.flatMap((item) => [questionAnswerKey(item), item.question])
  )
  const answeredQuestions = [
    ...questions.map((item, index) => ({
      key: questionAnswerKey(item),
      index,
      header: item.header,
      question: item.question,
      answer: answerForQuestion(initialAnswers, item)?.trim() || '—',
    })),
    ...Object.entries(initialAnswers)
      .filter(([question, answer]) => !questionKeySet.has(question) && answer.trim().length > 0)
      .map(([question, answer], index) => ({
        key: question,
        index: questions.length + index,
        header: 'Answered',
        question,
        answer,
      })),
  ]

  const shouldRenderAnsweredState = permission.status === 'allowed' && hasResolvedAnswers

  if (shouldRenderAnsweredState) {
    return (
      <section
        aria-label="Answers"
        className={cn('rounded-[20px] border border-border/50 bg-background px-4 py-3', className)}
      >
        <div className="flex min-w-0 items-center gap-1.5 text-muted-foreground">
          <MessageCircleQuestion className="size-3.5 shrink-0" aria-hidden />
          <span className="truncate text-[12px] font-medium text-secondary-text">Answers</span>
        </div>

        <div className="mt-3 space-y-3">
          {answeredQuestions.map((item) => (
            <div key={item.key} className="space-y-1">
              <p className="vestry-type-small m-0 text-[12px] font-medium text-muted-foreground">
                <EvidenceMarkdownInline markdown={item.header} liveEvidence={liveEvidence} />
              </p>
              <div className="flex items-start gap-2.5">
                <span className="flex h-6 w-6 shrink-0 items-center justify-start px-[7px]">
                  <span className="block translate-y-px text-[12px] font-medium tabular-nums leading-none text-subtle">
                    {item.index + 1}.
                  </span>
                </span>
                <div className="min-w-0 flex-1">
                  <p className="m-0 text-[13px] font-medium leading-snug text-foreground">
                    <EvidenceMarkdownInline markdown={item.question} liveEvidence={liveEvidence} />
                  </p>
                  <p className="mt-1 text-[12px] leading-snug text-secondary-text">
                    {item.answer === ASK_USER_QUESTION_SKIPPED_ANSWER ? (
                      'Skipped'
                    ) : (
                      <EvidenceMarkdownInline markdown={item.answer} liveEvidence={liveEvidence} />
                    )}
                  </p>
                </div>
              </div>
            </div>
          ))}
        </div>
      </section>
    )
  }

  const total = questions.length
  const safeIndex = Math.min(Math.max(activeIndex, 0), total - 1)
  const q = questions[safeIndex]!
  const activeSelectionKey = questionAnswerKey(q)
  const radioGroupName = `ask-q-${permission.callId}-${activeSelectionKey.slice(0, 24)}`

  const setSingle = (qtext: string, value: string) => {
    setSelections((prev) => ({ ...prev, [qtext]: value }))
    if (value !== OTHER_SENTINEL) {
      setOtherText((prev) => {
        const next = { ...prev }
        delete next[qtext]
        return next
      })
    }
  }

  /** Single-select: click again on the active option clears it (radio has no native uncheck). */
  const toggleSingleOption = (qtext: string, label: string) => {
    let shouldClearOther = false
    setSelections((prevSel) => {
      if (prevSel[qtext] === label) {
        shouldClearOther = true
        const next = { ...prevSel }
        delete next[qtext]
        return next
      }
      shouldClearOther = label !== OTHER_SENTINEL
      return { ...prevSel, [qtext]: label }
    })
    if (shouldClearOther) {
      setOtherText((o) => {
        if (!(qtext in o)) return o
        const next = { ...o }
        delete next[qtext]
        return next
      })
    }
  }

  const toggleMulti = (qtext: string, label: string) => {
    setSelections((prev) => {
      const cur = (prev[qtext] ?? '')
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
      const set = new Set(cur)
      if (set.has(label)) {
        set.delete(label)
      } else {
        set.add(label)
      }
      return { ...prev, [qtext]: [...set].join(', ') }
    })
  }

  const resolvedAnswer = (item: AskQuestionItem): string | null => {
    const answerKey = questionAnswerKey(item)
    if (item.multiSelect) {
      return (selections[answerKey] ?? '').trim() || null
    }
    const selection = selections[answerKey] ?? ''
    if (!selection) {
      return null
    }
    if (selection === OTHER_SENTINEL) {
      return (otherText[answerKey] ?? '').trim() || null
    }
    return selection
  }

  const buildAnswers = (): Record<string, string> | null => {
    const out: Record<string, string> = {}
    for (const item of questions) {
      const answer = resolvedAnswer(item)
      if (!answer) {
        return null
      }
      out[questionAnswerKey(item)] = answer
    }
    return out
  }

  const handleSubmit = async () => {
    const answers = buildAnswers()
    if (!answers || !onSubmit) {
      return
    }
    setBusy(true)
    try {
      await onSubmit(answers)
    } finally {
      setBusy(false)
    }
  }

  const handleContinue = () => {
    if (blocked || !resolvedAnswer(q)) {
      return
    }
    if (buildAnswers()) {
      void handleSubmit()
      return
    }
    const nextUnansweredIndex = questions.findIndex(
      (candidate, index) => index > safeIndex && !resolvedAnswer(candidate)
    )
    const targetIndex =
      nextUnansweredIndex >= 0
        ? nextUnansweredIndex
        : questions.findIndex((candidate, index) => index < safeIndex && !resolvedAnswer(candidate))
    if (targetIndex >= 0) {
      setActiveIndex(targetIndex)
    }
  }

  const handleCustomAnswerKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key !== 'Enter' || event.nativeEvent.isComposing || blocked || !resolvedAnswer(q)) {
      return
    }
    event.preventDefault()
    handleContinue()
  }

  const handleSkip = async () => {
    if (!onSkip && !onCancel) {
      return
    }
    const skippedAnswers = Object.fromEntries(
      questions.map((item) => [questionAnswerKey(item), ASK_USER_QUESTION_SKIPPED_ANSWER])
    )
    setBusy(true)
    try {
      if (onSkip) {
        await onSkip(skippedAnswers)
      } else {
        await onCancel?.()
      }
    } finally {
      setBusy(false)
    }
  }

  const blocked = Boolean(disabled) || busy || !onSubmit || (!onSkip && !onCancel)
  const answersReady = Boolean(resolvedAnswer(q))

  const goPrev = () => setActiveIndex((i) => Math.max(0, i - 1))
  const goNext = () => setActiveIndex((i) => Math.min(total - 1, i + 1))

  const otherLetterIndex = q.multiSelect ? -1 : q.options.length
  const handleCardKeyDownCapture = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'Escape' || blocked || !event.currentTarget.contains(event.target as Node)) {
      return
    }
    event.preventDefault()
    void handleSkip()
  }

  return (
    <section
      aria-label="questions"
      tabIndex={-1}
      className={cn(
        'rounded-[20px] border border-border/50 bg-background px-4 py-3 outline-none transition-opacity duration-200',
        (disabled || busy) && 'pointer-events-none opacity-60',
        className
      )}
      onKeyDownCapture={handleCardKeyDownCapture}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5 text-muted-foreground">
          <MessageCircleQuestion className="size-3.5 shrink-0" aria-hidden />
          <span className="truncate text-[12px] font-medium text-secondary-text">Questions</span>
        </div>
        <div className="flex items-center gap-0">
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            className="h-7 w-7 text-muted-foreground"
            disabled={blocked || safeIndex <= 0}
            onClick={goPrev}
            aria-label="previous question"
          >
            <ChevronUp className="size-3" />
          </Button>
          <span className="vestry-type-small min-w-[2.75rem] px-0.5 text-center text-[12px] tabular-nums text-muted-foreground">
            {safeIndex + 1} of {total}
          </span>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            className="h-7 w-7 text-muted-foreground"
            disabled={blocked || safeIndex >= total - 1}
            onClick={goNext}
            aria-label="next question"
          >
            <ChevronDown className="size-3" />
          </Button>
        </div>
      </div>

      <div className="mt-2 space-y-1">
        <p className="vestry-type-small m-0 py-[3px] text-[12px] font-medium text-subtle">
          <EvidenceMarkdownInline markdown={q.header} liveEvidence={liveEvidence} />
        </p>
        <p className="m-0 flex items-center gap-2.5">
          <span className="flex h-6 w-6 shrink-0 items-center justify-start px-[7px]">
            <span className="block translate-y-px text-[12px] font-medium tabular-nums leading-none text-subtle">
              {safeIndex + 1}.
            </span>
          </span>
          <span className="min-w-0 flex-1 text-[13px] font-medium leading-snug text-foreground">
            <EvidenceMarkdownInline markdown={q.question} liveEvidence={liveEvidence} />
          </span>
        </p>
      </div>

      {q.multiSelect ? (
        <div className="mt-2 space-y-0.5">
          {q.options.map((opt, idx) => {
            const cur = (selections[activeSelectionKey] ?? '')
              .split(',')
              .map((s) => s.trim())
              .filter(Boolean)
            const checked = cur.includes(opt.label)
            const letter = optionLetter(idx)
            return (
              <label
                key={opt.label}
                className={cn(
                  '-mx-px flex w-full cursor-pointer items-center gap-2.5 rounded-sm px-px py-1 transition-colors',
                  'hover:bg-surface-soft/80'
                )}
              >
                <OptionLetterSlot>
                  <OptionLetterTile active={checked} letter={letter} />
                </OptionLetterSlot>
                <input
                  type="checkbox"
                  className="sr-only"
                  checked={checked}
                  disabled={blocked}
                  onChange={() => toggleMulti(activeSelectionKey, opt.label)}
                />
                <span className="vestry-type-normal min-w-0 flex-1 text-[14px] leading-tight">
                  <OptionCaption opt={opt} liveEvidence={liveEvidence} />
                </span>
              </label>
            )
          })}
        </div>
      ) : (
        <div className="mt-2 space-y-0.5">
          {q.options.map((opt, idx) => {
            const letter = optionLetter(idx)
            const selected = selections[activeSelectionKey] === opt.label
            return (
              <label
                key={opt.label}
                className={cn(
                  '-mx-px flex w-full cursor-pointer items-center gap-2.5 rounded-sm px-px py-1 transition-colors',
                  'hover:bg-surface-soft/80'
                )}
              >
                <OptionLetterSlot>
                  <OptionLetterTile active={selected} letter={letter} />
                </OptionLetterSlot>
                <input
                  type="checkbox"
                  role="radio"
                  className="sr-only"
                  name={radioGroupName}
                  checked={selected}
                  disabled={blocked}
                  aria-checked={selected}
                  onChange={() => {
                    const wasSelected = selections[activeSelectionKey] === opt.label
                    toggleSingleOption(activeSelectionKey, opt.label)
                    if (!wasSelected && safeIndex < total - 1) goNext()
                  }}
                />
                <span className="vestry-type-normal min-w-0 flex-1 text-[14px] leading-tight">
                  <OptionCaption opt={opt} liveEvidence={liveEvidence} />
                </span>
              </label>
            )
          })}
          <div
            className={cn(
              '-mx-px flex w-full cursor-text items-center gap-2.5 rounded-sm px-px py-1 transition-colors',
              'hover:bg-surface-soft/80'
            )}
            onClick={(e) => {
              if (blocked) {
                return
              }
              const el = e.target as HTMLElement
              if (el.tagName === 'INPUT' && (el as HTMLInputElement).type === 'text') {
                return
              }
              if (selections[activeSelectionKey] === OTHER_SENTINEL) {
                toggleSingleOption(activeSelectionKey, OTHER_SENTINEL)
                return
              }
              document.getElementById(otherCustomInputId)?.focus()
            }}
            onKeyDown={(event) => {
              if (
                blocked ||
                (event.key !== 'Enter' && event.key !== ' ') ||
                (event.target as HTMLElement).tagName === 'INPUT'
              ) {
                return
              }
              event.preventDefault()
              document.getElementById(otherCustomInputId)?.focus()
            }}
          >
            <OptionLetterSlot>
              <OptionLetterTile
                active={selections[activeSelectionKey] === OTHER_SENTINEL}
                letter={otherLetterIndex >= 0 ? optionLetter(otherLetterIndex) : '?'}
              />
            </OptionLetterSlot>
            <input
              type="radio"
              className="pointer-events-none sr-only"
              name={radioGroupName}
              checked={selections[activeSelectionKey] === OTHER_SENTINEL}
              readOnly
              tabIndex={-1}
              aria-checked={selections[activeSelectionKey] === OTHER_SENTINEL}
            />
            <input
              id={otherCustomInputId}
              type="text"
              className="vestry-type-normal min-w-0 flex-1 border-0 bg-transparent py-0.5 text-[14px] leading-tight text-foreground outline-none ring-0 placeholder:text-[14px] placeholder:text-subtle focus:ring-0 disabled:opacity-50"
              placeholder="other..."
              value={otherText[activeSelectionKey] ?? ''}
              disabled={blocked}
              autoComplete="off"
              aria-label="other, type a custom answer"
              onFocus={() => {
                if (!blocked) {
                  setSingle(activeSelectionKey, OTHER_SENTINEL)
                }
              }}
              onChange={(e) =>
                setOtherText((prev) => ({ ...prev, [activeSelectionKey]: e.target.value }))
              }
              onKeyDown={handleCustomAnswerKeyDown}
            />
          </div>
        </div>
      )}

      <div
        data-testid="ask-question-actions"
        className="vestry-type-small mt-[80px] ml-auto flex w-fit flex-wrap items-center justify-end gap-1.5 pt-2 text-[12px]"
      >
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-7 gap-1.5 px-1.5 text-[12px] font-normal text-muted-foreground hover:text-strong"
          disabled={blocked}
          onClick={() => void handleSkip()}
        >
          <span className="flex items-center gap-1.5">
            Skip
            <span className="font-normal text-subtle">esc</span>
          </span>
        </Button>
        <Button
          type="button"
          size="sm"
          className="h-7 gap-1 rounded-md supports-[corner-shape:squircle]:rounded-[calc(var(--radius-md)*1.8)] px-2.5 text-[12px] font-medium"
          disabled={blocked || !answersReady}
          onClick={handleContinue}
        >
          Continue
          <span className="text-[12px] opacity-80" aria-hidden>
            {'\u21B5'}
          </span>
        </Button>
      </div>
    </section>
  )
}
