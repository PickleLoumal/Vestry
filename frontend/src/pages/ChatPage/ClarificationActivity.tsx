import { EvidenceMarkdownInline } from '@/components/widgets/AttributedAnswerRenderer'
import { MessageCircleQuestion } from '@/components/icons/AppIcons'
import { ASK_USER_QUESTION_SKIPPED_ANSWER } from './AskQuestionCard'
import { useMemo } from 'react'
import type { MaterializedToolEvidence } from '@vestry/runtime-contracts'
import { ActivityDisclosure } from './CommentaryDisclosure'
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
  return <div className="vestry-type-normal min-w-0">
    <ActivityDisclosure label={label} heading={<>
      <MessageCircleQuestion className="size-4 shrink-0" aria-hidden /><span>{labelContent}</span>
    </>}>
      {entries.length > 0 && <dl className="space-y-4">
        {entries.map(entry => <div key={entry.id} className="space-y-1">
          <dt className="text-strong"><EvidenceMarkdownInline markdown={entry.question} liveEvidence={liveEvidence} /></dt>
          <dd className="text-subtle"><EvidenceMarkdownInline
            markdown={entry.skipped || entry.answer === ASK_USER_QUESTION_SKIPPED_ANSWER ? 'Skipped' : entry.answer || (failed ? 'Cancelled' : 'Awaiting answer')}
            liveEvidence={liveEvidence} /></dd>
        </div>)}
      </dl>}
    </ActivityDisclosure>
  </div>
}
