import type { PluggableList } from 'unified'
import type { Components } from 'react-markdown'
import { cn } from '@/lib/utils'
import { AnswerMarkdown } from '@/components/widgets/AnswerMarkdownView'
import { answerPresentation } from '@/components/widgets/answerPresentation'
import './memory-markdown.css'

export function MemoryMarkdownRenderer({
  children,
  className,
  components,
  remarkPlugins,
}: {
  children: string
  className?: string
  components?: Components
  remarkPlugins?: PluggableList
}) {
  return (
    <div className="vestry-chat-markdown min-w-0">
      <article
        aria-label="Memory content"
        className={cn(
          'memory-markdown whitespace-normal break-words',
          answerPresentation.article,
          className
        )}
      >
        <AnswerMarkdown components={components} remarkPlugins={remarkPlugins}>
          {children}
        </AnswerMarkdown>
      </article>
    </div>
  )
}
