import { createElement, type ReactNode } from 'react'
import ReactMarkdown, { type Components, type ExtraProps, type Options } from 'react-markdown'
import type { PluggableList } from 'unified'
import rehypeKatex from 'rehype-katex'
import { VestryDataTable } from '@/components/ui/VestryDataTable'
import { cn } from '@/lib/utils'
import { answerMarkdownPlugins } from './answerMarkdown'
import { answerPresentation } from './answerPresentation'
import 'katex/dist/katex.min.css'

type InlineRenderer = (children: ReactNode, tag: string, node: ExtraProps['node']) => ReactNode

/** One element contract for static Markdown, live answers and Memory previews. */
export function createAnswerMarkdownComponents(
  renderInline: InlineRenderer = (children) => children
): Components {
  const inlineElements = {
    p: answerPresentation.paragraph,
    h1: answerPresentation.heading1,
    h2: answerPresentation.heading2,
    h3: answerPresentation.heading3,
    h4: answerPresentation.heading4,
    h5: answerPresentation.heading4,
    h6: answerPresentation.heading4,
    strong: 'font-semibold text-foreground',
    li: answerPresentation.listItem,
  }
  return {
    ...Object.fromEntries(
      Object.entries(inlineElements).map(([tag, presentation]) => [
        tag,
        ({
          children,
          node,
          className,
          ...props
        }: ExtraProps & { children?: ReactNode; className?: string }) =>
          createElement(
            tag,
            { ...props, className: cn(presentation, className) },
            renderInline(children, tag, node)
          ),
      ])
    ),
    a: ({ children, href, node, className, ...props }) => (
      <a
        {...props}
        href={href}
        target={href?.startsWith('http') ? '_blank' : undefined}
        rel={href?.startsWith('http') ? 'noreferrer' : undefined}
        className={cn(answerPresentation.link, className)}
      >
        {renderInline(children, 'a', node)}
      </a>
    ),
    code: ({ children, className, node: _node, ...props }) => (
      <code {...props} className={className || answerPresentation.inlineCode}>
        {children}
      </code>
    ),
    pre: ({ children, className, node: _node, ...props }) => (
      <pre {...props} className={cn(answerPresentation.codeBlock, className)}>
        {children}
      </pre>
    ),
    hr: ({ node: _node, className, ...props }) => (
      <hr {...props} className={cn(answerPresentation.thematicBreak, className)} />
    ),
    blockquote: ({ children, node: _node, className, ...props }) => (
      <blockquote {...props} className={cn(answerPresentation.blockquote, className)}>
        {children}
      </blockquote>
    ),
    ol: ({ children, node: _node, className, ...props }) => (
      <ol {...props} className={cn(answerPresentation.list, 'list-decimal', className)}>
        {children}
      </ol>
    ),
    ul: ({ children, node: _node, className, ...props }) => (
      <ul {...props} className={cn(answerPresentation.list, 'list-disc', className)}>
        {children}
      </ul>
    ),
    table: ({ children, node: _node, className, ...props }) => (
      <div className={answerPresentation.tableViewport}>
        <VestryDataTable
          {...props}
          stickyChatHeader
          className={cn(answerPresentation.table, className)}
        >
          {children}
        </VestryDataTable>
      </div>
    ),
    th: ({ children, node: _node, className, ...props }) => (
      <th {...props} className={cn(answerPresentation.tableHeadCell, className)}>
        {children}
      </th>
    ),
    td: ({ children, node: _node, className, ...props }) => (
      <td {...props} className={cn(answerPresentation.tableBodyCell, className)}>
        {children}
      </td>
    ),
  }
}

const components = createAnswerMarkdownComponents()

export function AnswerMarkdown({
  children,
  components: overrides,
  remarkPlugins = [],
  urlTransform,
}: {
  children: string
  components?: Components
  remarkPlugins?: PluggableList
  urlTransform?: Options['urlTransform']
}) {
  return (
    <ReactMarkdown
      remarkPlugins={[...answerMarkdownPlugins, ...remarkPlugins]}
      rehypePlugins={[rehypeKatex]}
      components={{ ...components, ...overrides }}
      skipHtml
      urlTransform={urlTransform}
    >
      {children}
    </ReactMarkdown>
  )
}
