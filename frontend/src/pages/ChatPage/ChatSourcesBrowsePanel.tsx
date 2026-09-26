import { WorkspaceIcon } from '@/components/chat-workspace/WorkspaceChrome'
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

/** Codex SourcesSidePanelList / SourceDetails: source title, address and provenance. */
export function ChatSourcesBrowsePanel({
  entries,
  files = [],
  onOpenFile,
}: {
  entries: ChatSourceBrowseEntry[]
  files?: ChatWorkspaceFile[]
  onOpenFile?: (file: ChatWorkspaceFile) => void
}) {
  if (!entries.length && !files.length)
    return <p className="cw-sources-empty">No sources in this conversation.</p>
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
        </li>
      ))}
    </ul>
  )
}
