import { EvidenceMarkdownInline } from '@/components/widgets/AttributedAnswerRenderer'
import { ChevronRightIcon } from '@/components/ui/Icons'
import { MessageCircleQuestion } from '@/components/icons/AppIcons'
import { ASK_USER_QUESTION_SKIPPED_ANSWER } from './AskQuestionCard'
import { useId, useMemo } from 'react'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { useCoordinatedDisclosure } from './ChatScrollLayoutContext'
import { CommentaryDisclosure } from './CommentaryDisclosure'
import type { ToolActivityDetails } from './types'

const record = (value: unknown): Record<string, unknown> =>
  value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
const text = (value: unknown) => typeof value === 'string' ? value : ''
const records = (value: unknown) => Array.isArray(value) ? value.map(record) : []

export function ClarificationActivity({ metadata, details, isActive, liveEvidence }: {
  metadata: Record<string, unknown>
  details: ToolActivityDetails | null
  isActive: boolean
  liveEvidence: MaterializedToolEvidence[]
}) {
  const entries = useMemo(() => {
    const args = record(details?.arguments ?? metadata.arguments)
    const questions = records(metadata.questions ?? args.questions)
    const answers = { ...record(args.answers), ...record(metadata.answers), ...record(metadata.answers_by_id) }
    const completed = records(metadata.answer_records)
    const source: Record<string, unknown>[] = completed.length ? completed : questions.length ? questions
      : Object.keys(answers).map(question => ({ question }))
    return source.flatMap((entry, index) => {
      const id = text(entry.question_id)
      const question = text(entry.question) || text(questions.find(item => item.question_id === id)?.question)
      if (!question) return []
      return [{ id: id || String(index), question,
        answer: text(entry.answer) || text(answers[id]) || text(answers[question]),
        skipped: entry.skipped === true }]
    })
  }, [metadata, details?.arguments])
  const answered = entries.filter(entry => Boolean(entry.answer) || entry.skipped).length
  const failed = details?.status === 'error' || metadata.status === 'denied'
  const count = answered || entries.length || 1
  const verb = answered ? 'Answered' : isActive ? 'Asking' : 'Asked'
  const noun = count === 1 ? 'question' : 'questions'
  const label = failed ? 'Question cancelled' : `${verb} ${count} ${noun}`
  const labelContent = failed ? label : <>{verb}{' '}<span className="text-foreground">{count}</span>{' '}{noun}</>
  const panelId = useId()
  const disclosure = useCoordinatedDisclosure({ autoExpanded: false, source: 'tool-row', targetId: panelId, label })
  if (isActive && !entries.length) return <div className="vestry-type-normal text-subtle">{labelContent}</div>
  return <div className="vestry-type-normal min-w-0">
    <button type="button" className="flex items-center gap-1.5 text-[color:var(--vcw-body)] text-left"
      aria-expanded={disclosure.expanded} aria-controls={panelId} onClick={disclosure.toggle}>
      <MessageCircleQuestion className="size-4 shrink-0" aria-hidden />
      <span>{labelContent}</span>
      <ChevronRightIcon className={`size-3 shrink-0 ${disclosure.expanded ? 'rotate-90' : ''}`} />
    </button>
    <CommentaryDisclosure id={panelId} open={disclosure.expanded} onAnimationComplete={disclosure.finishLayoutChange}>
      <dl className="vcw-activity-detail-rail space-y-4">
        {entries.map(entry => <div key={entry.id} className="space-y-1">
          <dt className="text-strong"><EvidenceMarkdownInline markdown={entry.question} liveEvidence={liveEvidence} /></dt>
          <dd className="text-subtle"><EvidenceMarkdownInline
            markdown={entry.skipped || entry.answer === ASK_USER_QUESTION_SKIPPED_ANSWER ? 'Skipped' : entry.answer || (failed ? 'Cancelled' : 'Awaiting answer')}
            liveEvidence={liveEvidence} /></dd>
        </div>)}
        {!entries.length && <div className="text-subtle">Question and answer content is unavailable in this saved record.</div>}
      </dl>
    </CommentaryDisclosure>
  </div>
}
