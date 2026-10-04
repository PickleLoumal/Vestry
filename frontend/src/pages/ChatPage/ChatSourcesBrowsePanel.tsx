import { WorkspaceIcon } from '@/components/chat-workspace/WorkspaceChrome'
import { MemoryContent } from '@/components/memory/MemoryContent'
import {
  MemorySourceDialog,
  MemoryTopicBody,
  MemoryTopicHeading,
} from '@/components/memory/MemoryTopicView'
import { MemorySourceLink } from '@/components/memory/MemorySourceLink'
import { ConversationSourceLink } from '@/components/memory/ConversationSourceLink'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useMemoryFile, useMemoryWiki } from '@/hooks/useMemoryFiles'
import type { WikiSource } from '@/shared/api/generated/model'
import type { ChatFileAttachment } from '@/components/chat/chatTurnQueue'
import { useState } from 'react'
import type { ChatSourceBrowseEntry } from './chatSources'
import type { ChatWorkspaceFile } from './chatWorkspaceFiles'
import { useChatAttachmentImageUrl } from './useChatAttachmentImageUrl'

function PageIcon({ domain }: { domain: string }) {
  const [failed, setFailed] = useState(false)
  return failed ? (
    <span className="cw-source-initial" aria-hidden>
      {domain[0]?.toUpperCase()}
    </span>
  ) : (
    <img
      className="cw-source-thumbnail"
      src={`https://www.google.com/s2/favicons?domain=${encodeURIComponent(domain)}&sz=32`}
      alt=""
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
    />
  )
}

function AttachmentThumbnail({ file }: { file: ChatFileAttachment }) {
  const url = useChatAttachmentImageUrl({ ...file, detail: 'auto' })
  return url ? (
    <img className="cw-source-thumbnail" src={url} alt="" />
  ) : (
    <WorkspaceIcon name="document" />
  )
}

function MemorySourceDetails({
  entry,
  onOpenSource,
}: { entry: ChatSourceBrowseEntry; onOpenSource: (entry: ChatSourceBrowseEntry) => void }) {
  const { me } = useUserAuth()
  const { data } = useMemoryWiki(me?.id ?? null)
  const [source, setSource] = useState<WikiSource | null>(null)
  const page = data?.pages.find((page) => page.id === entry.referenceId)
  const title = entry.title ?? page?.title ?? 'Memory'
  const summary = entry.summary ?? page?.summary ?? ''
  const body = entry.body ?? page?.body ?? ''
  const sources = entry.sources ?? page?.sources ?? []
  return (
    <div className="px-4 pb-20 pt-8">
      <header className="mb-9">
        <MemoryTopicHeading title={title} summary={summary} updatedAt={page?.updated_at} />
      </header>
      <MemoryTopicBody
        page={{ body, sources }}
        pages={data?.pages ?? []}
        onOpenSource={setSource}
        onOpenTopic={(id) => {
          const target = data?.pages.find((page) => page.id === id)
          if (target)
            onOpenSource({
              url: `/memory?topic=${encodeURIComponent(id)}`,
              domain: 'Memory',
              kind: 'memory',
              referenceId: id,
              title: target.title,
              summary: target.summary,
              body: target.body,
              sources: target.sources,
            })
        }}
      />
      <MemorySourceDialog userId={me?.id ?? null} source={source} onClose={() => setSource(null)} />
    </div>
  )
}

function ConversationSourceDetails({ entry }: { entry: ChatSourceBrowseEntry }) {
  const { me } = useUserAuth()
  const path = `sessions/${entry.referenceId}.jsonl`
  const { data } = useMemoryFile(me?.id ?? null, entry.body ? null : path, 2, 20)
  return (
    <>
      <ConversationSourceLink sessionId={entry.referenceId!} />
      {(entry.body || data?.content) && (
        <div className="mt-3">
          <MemoryContent content={entry.body ?? data!.content} path={entry.body ? '' : path} />
        </div>
      )}
    </>
  )
}

/** Codex SourcesSidePanelList / SourceDetails: source title, address and provenance. */
export function ChatSourcesBrowsePanel({
  entries,
  files = [],
  onOpenFile,
  onOpenSource,
}: {
  entries: ChatSourceBrowseEntry[]
  files?: ChatWorkspaceFile[]
  onOpenFile?: (file: ChatWorkspaceFile) => void
  onOpenSource: (entry: ChatSourceBrowseEntry) => void
}) {
  if (!entries.length && !files.length) return null
  return (
    <ul className="cw-source-details" aria-label="Conversation sources">
      {[...files].reverse().map((file) => (
        <li key={file.id}>
          <button
            type="button"
            className="cw-source-heading"
            aria-label={file.name}
            onClick={() => onOpenFile?.(file)}
          >
            <span className="cw-source-icon cw-source-file-icon">
              {!('proposals' in file) && file.mediaType.startsWith('image/') ? (
                <AttachmentThumbnail file={file} />
              ) : (
                <WorkspaceIcon
                  name={
                    file.mediaType.includes('csv') || /\.csv$/i.test(file.name)
                      ? 'spreadsheet'
                      : 'document'
                  }
                />
              )}
            </span>
            <span className="cw-source-text">
              <span className="cw-source-title">{file.name}</span>
              <span className="cw-source-address">{file.relativePath}</span>
              <span className="cw-source-description">
                {'proposals' in file ? 'Generated from chat reply' : 'Attached to the conversation'}
              </span>
            </span>
          </button>
        </li>
      ))}
      {entries.map((entry) => (
        <li key={entry.url}>
          {entry.kind === 'memory' ? (
            <MemorySourceLink
              id={entry.referenceId!}
              note={entry.title ?? ''}
              title={entry.body ? entry.title : undefined}
              onOpen={(title) => onOpenSource({ ...entry, title })}
            />
          ) : entry.kind === 'conversation' ? (
            <ConversationSourceLink
              sessionId={entry.referenceId!}
              onOpen={(title) => onOpenSource({ ...entry, title })}
            />
          ) : (
            <a
              className="cw-source-heading"
              href={entry.url}
              target="_blank"
              rel="noopener noreferrer"
            >
              <span className="cw-source-icon">
                <PageIcon domain={entry.domain} />
              </span>
              <span className="cw-source-text">
                <span className="cw-source-title">{entry.title || entry.domain}</span>
                <span className="cw-source-address">{entry.url}</span>
              </span>
            </a>
          )}
        </li>
      ))}
    </ul>
  )
}

export function ChatSourceDetail({
  entry,
  onOpenSource,
}: { entry: ChatSourceBrowseEntry; onOpenSource: (entry: ChatSourceBrowseEntry) => void }) {
  return (
    <article className={entry.kind === 'memory' ? '' : 'px-4 py-4'} aria-label="Source details">
      {entry.kind === 'memory' ? (
        <MemorySourceDetails entry={entry} onOpenSource={onOpenSource} />
      ) : (
        <ConversationSourceDetails entry={entry} />
      )}
    </article>
  )
}
