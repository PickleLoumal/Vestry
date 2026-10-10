import { cn } from '@/lib/utils'
import ReactMarkdown, { type Components } from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import 'katex/dist/katex.min.css'
import './memory-markdown.css'

const components: Components = {
  table: ({ children }) => (
    <div className="my-6 overflow-x-auto">
      <table className="!my-0">{children}</table>
    </div>
  ),
}

export function MemoryMarkdownRenderer({
  children,
  className,
  components: overrides,
}: {
  children: string
  className?: string
  components?: Components
}) {
  return (
    <article
      aria-label="Memory content"
      className={cn(
        'memory-markdown prose prose-zinc dark:prose-invert min-w-0 max-w-none whitespace-normal break-words prose-headings:font-medium prose-headings:tracking-tight prose-a:text-foreground prose-a:underline-offset-4',
        className
      )}
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm, [remarkMath, { singleDollarTextMath: false }]]}
        rehypePlugins={[rehypeKatex]}
        components={{ ...components, ...overrides }}
      >
        {children}
      </ReactMarkdown>
    </article>
  )
}
