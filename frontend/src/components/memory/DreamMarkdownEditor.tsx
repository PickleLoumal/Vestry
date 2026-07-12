import {
  $convertFromMarkdownString,
  $convertToMarkdownString,
  TRANSFORMERS,
} from '@lexical/markdown'
import { LexicalComposer } from '@lexical/react/LexicalComposer'
import { useLexicalComposerContext } from '@lexical/react/LexicalComposerContext'
import { ContentEditable } from '@lexical/react/LexicalContentEditable'
import { EditorRefPlugin } from '@lexical/react/LexicalEditorRefPlugin'
import { LexicalErrorBoundary } from '@lexical/react/LexicalErrorBoundary'
import { HistoryPlugin } from '@lexical/react/LexicalHistoryPlugin'
import { ListPlugin } from '@lexical/react/LexicalListPlugin'
import { MarkdownShortcutPlugin } from '@lexical/react/LexicalMarkdownShortcutPlugin'
import { OnChangePlugin } from '@lexical/react/LexicalOnChangePlugin'
import { RichTextPlugin } from '@lexical/react/LexicalRichTextPlugin'
import type { EditorState, Klass, LexicalEditor, LexicalNode } from 'lexical'
import { type Ref, useEffect, useMemo, useRef } from 'react'

const EXTERNAL_MARKDOWN_SYNC_TAG = 'dream-profile-external-markdown'

const MARKDOWN_NODES = Array.from(
  new Set(
    TRANSFORMERS.flatMap((transformer) =>
      'dependencies' in transformer ? transformer.dependencies : []
    )
  )
) as Klass<LexicalNode>[]

const editorTheme = {
  heading: {
    h1: 'mb-5 mt-10 text-[24px] font-semibold tracking-tight text-zinc-950 first:mt-0',
    h2: 'mb-4 mt-8 text-[20px] font-medium tracking-tight text-zinc-900 first:mt-0',
    h3: 'mb-3 mt-6 text-[16px] font-medium tracking-tight text-zinc-900 first:mt-0',
  },
  paragraph: 'mb-4 text-[16px] font-normal leading-7 text-zinc-800 last:mb-0',
  quote: 'my-6 border-l border-zinc-200 pl-4 text-zinc-600',
  link: 'underline decoration-zinc-300 underline-offset-2 hover:decoration-zinc-600',
  list: {
    ul: 'my-4 list-outside list-disc space-y-2.5 pl-5',
    ol: 'my-4 list-outside list-decimal space-y-2.5 pl-5',
    listitem: 'pl-1 text-[16px] leading-7 text-zinc-800 marker:text-zinc-400',
    nested: {
      listitem: 'list-none',
    },
  },
  text: {
    bold: 'font-semibold text-zinc-900',
    italic: 'italic',
    strikethrough: 'line-through',
    underline: 'underline',
    underlineStrikethrough: 'underline line-through',
    code: 'rounded-sm bg-zinc-100 px-1 py-0.5 font-mono text-[13px] text-zinc-900',
  },
}

function MarkdownValuePlugin({
  markdown,
  onMarkdownChange,
}: {
  markdown: string
  onMarkdownChange: (markdown: string) => void
}) {
  const [editor] = useLexicalComposerContext()
  const lastEmittedMarkdownRef = useRef<string | null>(null)

  useEffect(() => {
    if (lastEmittedMarkdownRef.current === markdown) return
    lastEmittedMarkdownRef.current = markdown
    editor.update(
      () => {
        $convertFromMarkdownString(markdown, TRANSFORMERS, undefined, true)
      },
      { tag: EXTERNAL_MARKDOWN_SYNC_TAG }
    )
  }, [editor, markdown])

  return (
    <OnChangePlugin
      ignoreSelectionChange
      onChange={(editorState: EditorState, _editor, tags) => {
        if (tags.has(EXTERNAL_MARKDOWN_SYNC_TAG)) return
        editorState.read(() => {
          const nextMarkdown = $convertToMarkdownString(TRANSFORMERS, undefined, true)
          lastEmittedMarkdownRef.current = nextMarkdown
          onMarkdownChange(nextMarkdown)
        })
      }}
    />
  )
}

function Placeholder() {
  return (
    <div className="pointer-events-none absolute left-0 top-0 text-[16px] leading-7 text-zinc-300">
      Start writing the Dream-maintained profile...
    </div>
  )
}

export function DreamMarkdownEditor({
  markdown,
  onMarkdownChange,
  editorRef,
}: {
  markdown: string
  onMarkdownChange: (markdown: string) => void
  editorRef?: Ref<LexicalEditor>
}) {
  const initialConfig = useMemo(
    () => ({
      namespace: 'VestryDreamMarkdownEditor',
      nodes: MARKDOWN_NODES,
      theme: editorTheme,
      onError(error: Error) {
        throw error
      },
    }),
    []
  )

  return (
    <LexicalComposer initialConfig={initialConfig}>
      <div className="relative min-h-[520px]" data-testid="dream-profile-body-editor">
        <RichTextPlugin
          contentEditable={
            <ContentEditable
              className="min-h-[520px] max-w-none text-zinc-800 outline-none focus:outline-none focus-visible:outline-none"
              data-testid="dream-profile-body"
              aria-placeholder="Start writing the Dream-maintained profile"
              placeholder={<Placeholder />}
              spellCheck
            />
          }
          placeholder={<Placeholder />}
          ErrorBoundary={LexicalErrorBoundary}
        />
        <HistoryPlugin />
        {editorRef ? <EditorRefPlugin editorRef={editorRef} /> : null}
        <ListPlugin />
        <MarkdownShortcutPlugin transformers={TRANSFORMERS} />
        <MarkdownValuePlugin markdown={markdown} onMarkdownChange={onMarkdownChange} />
      </div>
    </LexicalComposer>
  )
}
