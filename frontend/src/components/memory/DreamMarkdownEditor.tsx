import { answerPresentation } from '@/components/widgets/answerPresentation'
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
    h1: answerPresentation.heading1,
    h2: answerPresentation.heading2,
    h3: answerPresentation.heading3,
  },
  paragraph: answerPresentation.paragraph,
  quote: answerPresentation.blockquote,
  link: answerPresentation.link,
  list: {
    ul: `${answerPresentation.list} list-outside list-disc`,
    ol: `${answerPresentation.list} list-outside list-decimal`,
    listitem: answerPresentation.listItem,
    nested: {
      listitem: 'list-none',
    },
  },
  text: {
    bold: 'font-semibold text-foreground',
    italic: 'italic',
    strikethrough: 'line-through',
    underline: 'underline',
    underlineStrikethrough: 'underline line-through',
    code: answerPresentation.inlineCode,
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
    <div className="vestry-type-normal pointer-events-none absolute left-0 top-0 text-disabled">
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
              className="vestry-type-normal vestry-text-primary min-h-[520px] max-w-none outline-none [font-family:var(--font-family-sans)] focus:outline-none focus-visible:outline-none"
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
