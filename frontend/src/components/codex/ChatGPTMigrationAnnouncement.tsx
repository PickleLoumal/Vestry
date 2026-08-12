import { useEffect, useMemo, useRef } from 'react'

const RENDERER_URL = '/codex-migration/renderer.html'
const MESSAGE_SOURCE = 'vestry-codex-migration-announcement'

export type ChatGPTMigrationAnnouncementProps = {
  className?: string
  onDismissed?: () => void
  reduceMotion?: boolean
}

type MigrationMessage = {
  source: typeof MESSAGE_SOURCE
  type: 'dismissed'
}

export function ChatGPTMigrationAnnouncement({
  className,
  onDismissed,
  reduceMotion = false,
}: ChatGPTMigrationAnnouncementProps) {
  const frameRef = useRef<HTMLIFrameElement>(null)
  const src = useMemo(() => {
    const parameters = new URLSearchParams({
      reduceMotion: String(reduceMotion),
      revision: 'vestry-copy-5',
    })
    return `${RENDERER_URL}?${parameters}`
  }, [reduceMotion])

  useEffect(() => {
    const handleMessage = (event: MessageEvent<MigrationMessage>) => {
      if (
        event.source !== frameRef.current?.contentWindow ||
        event.data?.source !== MESSAGE_SOURCE
      ) {
        return
      }
      if (event.data.type === 'dismissed') onDismissed?.()
    }

    window.addEventListener('message', handleMessage)
    return () => window.removeEventListener('message', handleMessage)
  }, [onDismissed])

  return (
    <iframe className={className} ref={frameRef} src={src} title="Welcome to Vestry" />
  )
}
