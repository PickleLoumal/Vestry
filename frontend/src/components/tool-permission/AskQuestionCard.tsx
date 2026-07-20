import { Button } from '@/components/ui/Button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { FactSpan } from '@/components/widgets/FactSpan'
import { cn } from '@/lib/utils'
import type { FactRow, VerifiedClaim } from '@/shared/api/streaming'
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

type InlineFactRenderCtx = {
  factLookup: ReadonlyMap<string, FactRow>
  claimLookup: ReadonlyMap<string, VerifiedClaim>
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
}

const INLINE_FACT_REF_RE = /(?:\[ref:([A-Za-z0-9_:-]+)\]|\{\{FACT:([^}]+)\}\})/g

const renderInlineFactRefs = (
  text: string,
  ctx: InlineFactRenderCtx,
  keyPrefix: string
): ReactNode => {
  const nodes: ReactNode[] = []
  let cursor = 0

  for (const [index, match] of Array.from(text.matchAll(INLINE_FACT_REF_RE)).entries()) {
    const factId = (match[1] ?? match[2] ?? '').trim()
    const tokenIndex = match.index ?? 0
    if (tokenIndex > cursor) {
      nodes.push(text.slice(cursor, tokenIndex))
    }
    const fact = ctx.factLookup.get(factId)
    if (fact) {
      nodes.push(
        <FactSpan
          key={`${keyPrefix}-fact-${index}-${factId}`}
          fact={fact}
          verification={ctx.claimLookup.get(factId) ?? null}
          selected={ctx.selectedFactId === fact.id}
          onSelect={ctx.onFactSelect}
        />
      )
    } else {
      nodes.push(match[0])
    }
    cursor = tokenIndex + match[0].length
  }

  if (cursor < text.length) {
    nodes.push(text.slice(cursor))
  }
  return nodes.length > 0 ? nodes : text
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
  inlineFactCtx,
  optionLabel,
}: {
  description: string
  inlineFactCtx: InlineFactRenderCtx
  optionLabel: string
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
            'block min-w-0 max-w-full overflow-hidden whitespace-nowrap text-zinc-400',
            isOverflowing &&
              '[mask-image:linear-gradient(to_right,#000_calc(100%_-_20px),transparent)]'
          )}
          onMouseEnter={measureOverflow}
        >
          {renderInlineFactRefs(
            description,
            inlineFactCtx,
            `option-description-preview-${optionLabel}`
          )}
        </span>
      </TooltipTrigger>
      {isOverflowing ? (
        <TooltipContent
          side="top"
          align="end"
          className="w-max max-w-[22rem] whitespace-normal px-2.5 py-1.5 text-[11px] leading-snug text-zinc-600"
        >
          {renderInlineFactRefs(
            description,
            inlineFactCtx,
            `option-description-${optionLabel}`
          )}
        </TooltipContent>
      ) : null}
    </Tooltip>
  )
}

function OptionCaption({
  opt,
  inlineFactCtx,
}: {
  opt: AskQuestionOption
  inlineFactCtx: InlineFactRenderCtx
}) {
  return (
    <span className="flex min-w-0 max-w-full items-center gap-2 align-middle">
      <span className="shrink-0 text-zinc-800">
        {renderInlineFactRefs(opt.label, inlineFactCtx, `option-label-${opt.label}`)}
      </span>
      {opt.description ? (
        <OptionDescription
          description={opt.description}
          inlineFactCtx={inlineFactCtx}
          optionLabel={opt.label}
        />
      ) : null}
    </span>
  )
}

/** Letter tile: unselected = gray outline + hollow; selected = filled. Inner glyph centered (line-box / font metrics). */
function OptionLetterTile({ active, letter }: { active: boolean; letter: string }) {
  return (
    <span
      className={cn(
        'box-border grid h-5 w-5 shrink-0 place-items-center rounded-sm border text-[10px] font-semibold tabular-nums transition-colors',
        active
          ? 'border-zinc-900 bg-zinc-900 text-white'
          : 'border-zinc-200 bg-transparent text-zinc-600'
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
  disabled?: boolean
  className?: string
  facts?: FactRow[]
  verifiedClaims?: VerifiedClaim[]
  selectedFactId?: string | null
  onFactSelect?: (factId: string) => void
  onSubmit?: (answers: Record<string, string>) => Promise<void> | void
  onSkip?: (answers: Record<string, string>) => Promise<void> | void
  onCancel?: () => Promise<void> | void
}

export function AskQuestionCard({
  permission,
  disabled,
  className,
  facts = [],
  verifiedClaims = [],
  selectedFactId,
  onFactSelect,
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
  const factLookup = useMemo(() => new Map(facts.map((fact) => [fact.id, fact])), [facts])
  const claimLookup = useMemo(
    () => new Map(verifiedClaims.map((claim) => [claim.fact_id, claim])),
    [verifiedClaims]
  )
  const inlineFactCtx = useMemo(
    (): InlineFactRenderCtx => ({
      factLookup,
      claimLookup,
      selectedFactId,
      onFactSelect,
    }),
    [claimLookup, factLookup, onFactSelect, selectedFactId]
  )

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
          'rounded-[20px] border border-zinc-200/50 bg-white px-4 py-3 text-center text-[13px] text-zinc-500',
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
      <div
        role="region"
        aria-label="Answers"
        className={cn('rounded-[20px] border border-zinc-200/50 bg-white px-4 py-3', className)}
      >
        <div className="flex min-w-0 items-center gap-1.5 text-zinc-500">
          <MessageCircleQuestion className="size-3.5 shrink-0" aria-hidden />
          <span className="truncate text-[12px] font-medium text-zinc-600">Answers</span>
        </div>

        <div className="mt-3 space-y-3">
          {answeredQuestions.map((item) => (
            <div key={item.key} className="space-y-1">
              <p className="m-0 text-[11px] font-medium text-zinc-500">{item.header}</p>
              <div className="flex items-start gap-2.5">
                <span className="flex h-6 w-6 shrink-0 items-center justify-start px-[7px]">
                  <span className="block translate-y-px text-[13px] font-medium tabular-nums leading-none text-zinc-400">
                    {item.index + 1}.
                  </span>
                </span>
                <div className="min-w-0 flex-1">
                  <p className="m-0 text-[13px] font-medium leading-snug text-zinc-900">
                    {renderInlineFactRefs(
                      item.question,
                      inlineFactCtx,
                      `answered-question-${item.index}`
                    )}
                  </p>
                  <p className="mt-1 text-[13px] leading-snug text-zinc-600">
                    {renderInlineFactRefs(
                      item.answer === ASK_USER_QUESTION_SKIPPED_ANSWER
                        ? 'Skipped'
                        : item.answer,
                      inlineFactCtx,
                      `answered-answer-${item.index}`
                    )}
                  </p>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>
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

  const buildAnswers = (): Record<string, string> | null => {
    const out: Record<string, string> = {}
    for (const item of questions) {
      const qtext = questionAnswerKey(item)
      if (item.multiSelect) {
        const raw = (selections[qtext] ?? '').trim()
        if (!raw) {
          return null
        }
        out[qtext] = raw
        continue
      }
      const sel = selections[qtext] ?? ''
      if (!sel) {
        return null
      }
      if (sel === OTHER_SENTINEL) {
        const custom = (otherText[qtext] ?? '').trim()
        if (!custom) {
          return null
        }
        out[qtext] = custom
      } else {
        out[qtext] = sel
      }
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
  const answersReady = Boolean(buildAnswers())

  const goPrev = () => setActiveIndex((i) => Math.max(0, i - 1))
  const goNext = () => setActiveIndex((i) => Math.min(total - 1, i + 1))

  const otherLetterIndex = q.multiSelect ? -1 : q.options.length
  const handleCardKeyDownCapture = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'Escape' || blocked) {
      return
    }
    event.preventDefault()
    void handleSkip()
  }

  return (
    <div
      role="region"
      aria-label="questions"
      tabIndex={-1}
      className={cn(
        'rounded-t-[20px] rounded-b-none border border-b-0 border-zinc-200/50 bg-white px-4 py-3 outline-none transition-opacity duration-200',
        (disabled || busy) && 'pointer-events-none opacity-60',
        className
      )}
      onKeyDownCapture={handleCardKeyDownCapture}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5 text-zinc-500">
          <MessageCircleQuestion className="size-3.5 shrink-0" aria-hidden />
          <span className="truncate text-[12px] font-medium text-zinc-600">Questions</span>
        </div>
        <div className="flex items-center gap-0">
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            className="h-7 w-7 text-zinc-500"
            disabled={blocked || safeIndex <= 0}
            onClick={goPrev}
            aria-label="previous question"
          >
            <ChevronUp className="size-3" />
          </Button>
          <span className="min-w-[2.75rem] px-0.5 text-center text-[11px] tabular-nums text-zinc-500">
            {safeIndex + 1} of {total}
          </span>
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            className="h-7 w-7 text-zinc-500"
            disabled={blocked || safeIndex >= total - 1}
            onClick={goNext}
            aria-label="next question"
          >
            <ChevronDown className="size-3" />
          </Button>
        </div>
      </div>

      <div className="mt-2 space-y-1">
        <p className="m-0 py-[3px] text-[10px] font-medium text-zinc-400">{q.header}</p>
        <p className="m-0 flex items-center gap-2.5">
          <span className="flex h-6 w-6 shrink-0 items-center justify-start px-[7px]">
            <span className="block translate-y-px text-[13px] font-medium tabular-nums leading-none text-zinc-400">
              {safeIndex + 1}.
            </span>
          </span>
          <span className="min-w-0 flex-1 text-[13px] font-medium leading-snug text-zinc-900">
            {renderInlineFactRefs(q.question, inlineFactCtx, `question-${safeIndex}`)}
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
                  'hover:bg-zinc-50/80'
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
                <span className="min-w-0 flex-1 text-[13px] leading-tight">
                  <OptionCaption opt={opt} inlineFactCtx={inlineFactCtx} />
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
                  'hover:bg-zinc-50/80'
                )}
                onClick={(e) => {
                  if (blocked) return
                  e.preventDefault()
                  const wasSelected = selections[activeSelectionKey] === opt.label
                  toggleSingleOption(activeSelectionKey, opt.label)
                  if (!wasSelected && safeIndex < total - 1) {
                    goNext()
                  }
                }}
              >
                <OptionLetterSlot>
                  <OptionLetterTile active={selected} letter={letter} />
                </OptionLetterSlot>
                <input
                  type="radio"
                  className="pointer-events-none sr-only"
                  name={radioGroupName}
                  checked={selected}
                  readOnly
                  tabIndex={-1}
                  aria-checked={selected}
                />
                <span className="min-w-0 flex-1 text-[13px] leading-tight">
                  <OptionCaption opt={opt} inlineFactCtx={inlineFactCtx} />
                </span>
              </label>
            )
          })}
          <div
            className={cn(
              '-mx-px flex w-full cursor-text items-center gap-2.5 rounded-sm px-px py-1 transition-colors',
              'hover:bg-zinc-50/80'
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
              className="min-w-0 flex-1 border-0 bg-transparent py-0.5 text-[13px] leading-tight text-zinc-900 outline-none ring-0 placeholder:text-zinc-400 focus:ring-0 disabled:opacity-50"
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
              onKeyDown={(e) => {
                if (e.key !== 'Enter' || e.nativeEvent.isComposing || blocked) {
                  return
                }
                const answers = buildAnswers()
                if (!answers) {
                  return
                }
                e.preventDefault()
                void handleSubmit()
              }}
            />
          </div>
        </div>
      )}

      <div className="mt-[80px] flex flex-wrap items-center justify-end gap-1.5 pt-2">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-7 gap-1.5 px-1.5 text-[12px] font-normal text-zinc-500 hover:text-zinc-800"
          disabled={blocked}
          onClick={() => void handleSkip()}
        >
          <span className="flex items-center gap-1.5">
            Skip
            <span className="font-normal text-zinc-400">esc</span>
          </span>
        </Button>
        <Button
          type="button"
          size="sm"
          className="h-7 gap-1 rounded-md px-2.5 text-[12px] font-medium"
          disabled={blocked || !answersReady}
          onClick={() => void handleSubmit()}
        >
          Continue
          <span className="text-[11px] opacity-80" aria-hidden>
            {'\u21B5'}
          </span>
        </Button>
      </div>
    </div>
  )
}
