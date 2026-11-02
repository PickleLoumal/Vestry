import type { PluggableList } from 'unified'
import type { Components } from 'react-markdown'
import type { AnchorHTMLAttributes } from 'react'
import { Link } from 'react-router'
import { ChatSourceLink } from '@/components/chat/ChatSourceLink'
import { cn } from '@/lib/utils'
import { AnswerMarkdown } from '@/components/widgets/AnswerMarkdownView'
import { answerPresentation } from '@/components/widgets/answerPresentation'
import './memory-markdown.css'

/** Memory files are source identities, not application document routes. */
export function MemoryMarkdownLink({ href, ...props }: AnchorHTMLAttributes<HTMLAnchorElement>) {
  const conversation = /^sessions\/([^/#]+)\.jsonl(?:#L\d+(?:-L?\d+)?)?$/.exec(href ?? '')
  return conversation ? (
    <Link {...props} to={`/chat?session=${encodeURIComponent(conversation[1])}`} />
  ) : (
    <ChatSourceLink {...props} href={href} />
  )
}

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
        <AnswerMarkdown
          components={{
            a: ({ node, href, className, ...props }) => (
              <MemoryMarkdownLink
                {...props}
                href={href}
                target={href?.startsWith('http') ? '_blank' : undefined}
                rel={href?.startsWith('http') ? 'noreferrer' : undefined}
                className={cn(answerPresentation.link, className)}
              />
            ),
            ...components,
          }}
          remarkPlugins={remarkPlugins}
        >
          {children}
        </AnswerMarkdown>
      </article>
    </div>
  )
}
