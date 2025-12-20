import React from 'react'
import ReactMarkdown from 'react-markdown'
import type { MarkdownWidget } from './types'

export const Markdown: React.FC<MarkdownWidget> = ({ title, content }) => {
  return (
    <div className="w-full py-2">
      {title && (
        <div className="text-[9px] font-mono uppercase tracking-[0.15em] text-[#999] mb-4">
          {title}
        </div>
      )}
      <div className="prose prose-sm prose-neutral max-w-none font-sans text-black leading-relaxed">
        <ReactMarkdown
          components={{
            p: ({ children }) => <p className="mb-4 last:mb-0 text-[16px] font-normal text-black leading-7">{children}</p>,
            strong: ({ children }) => <span className="font-semibold text-black">{children}</span>,
            ul: ({ children }) => <ul className="list-none pl-0 mb-4 space-y-3">{children}</ul>,
            li: ({ children }) => (
              <li className="flex gap-3 text-[15px] font-normal text-black/80">
                <span className="text-black font-mono text-[10px] pt-1.5">•</span>
                <span>{children}</span>
              </li>
            ),
            h1: ({ children }) => <h3 className="text-xl font-serif font-medium text-black mt-10 mb-6 tracking-tight border-b border-[#F5F5F5] pb-2">{children}</h3>,
            h2: ({ children }) => <h4 className="text-lg font-serif font-medium text-black mt-8 mb-4 tracking-tight">{children}</h4>,
            h3: ({ children }) => <h5 className="text-[10px] font-mono uppercase tracking-widest text-[#999] mt-6 mb-3">{children}</h5>,
            blockquote: ({ children }) => (
              <blockquote className="border-l-2 border-black pl-6 py-1 my-8 italic text-[#444] font-serif text-lg leading-relaxed">
                {children}
              </blockquote>
            ),
            code: ({ children }) => (
              <code className="bg-[#F5F5F5] px-1.5 py-0.5 text-[12px] font-mono text-black border border-[#E6E6E6]">
                {children}
              </code>
            ),
          }}
        >
          {content}
        </ReactMarkdown>
      </div>
    </div>
  )
}
