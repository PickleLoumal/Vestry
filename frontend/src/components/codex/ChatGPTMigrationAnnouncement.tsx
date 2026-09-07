import buttonSurfaceCss from '@/components/ui/button-surface.css?inline'
import { Knowledge02Icon, MoneyReceiveFlow01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

const RENDERER_URL = '/codex-migration/renderer.html'
const MESSAGE_SOURCE = 'vestry-codex-migration-announcement'

export type ChatGPTMigrationAnnouncementProps = {
  className?: string
  onDismissed?: () => void
  reduceMotion?: boolean
}

type MigrationMessage = {
  source: typeof MESSAGE_SOURCE
  type: 'dismissed' | 'ready'
}

export function ChatGPTMigrationAnnouncement({
  className,
  onDismissed,
  reduceMotion = false,
}: ChatGPTMigrationAnnouncementProps) {
  const frameRef = useRef<HTMLIFrameElement>(null)
  const [benefitIconTargets, setBenefitIconTargets] = useState<Array<HTMLElement | null>>([])
  const syncBenefitIconTargets = useCallback(() => {
    const frameDocument = frameRef.current?.contentDocument
    if (frameDocument) {
      let style = frameDocument.querySelector<HTMLStyleElement>('[data-vestry-button-surface]')
      if (!style) {
        style = frameDocument.createElement('style')
        style.dataset.vestryButtonSurface = 'true'
        frameDocument.head.appendChild(style)
      }
      style.textContent = buttonSurfaceCss
    }
    setBenefitIconTargets(
      [0, 1].map(
        (index) =>
          frameDocument?.querySelector<HTMLElement>(
            `[data-vestry-benefit-icon-index="${index}"]`
          ) ?? null
      )
    )
  }, [])
  const src = useMemo(() => {
    const parameters = new URLSearchParams({
      reduceMotion: String(reduceMotion),
      revision: 'vestry-welcome-15',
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
      if (event.data.type === 'dismissed') {
        onDismissed?.()
        return
      }
      syncBenefitIconTargets()
    }

    window.addEventListener('message', handleMessage)
    return () => window.removeEventListener('message', handleMessage)
  }, [onDismissed, syncBenefitIconTargets])

  return (
    <>
      <iframe
        className={className}
        ref={frameRef}
        src={src}
        title="Welcome to Vestry"
        onLoad={syncBenefitIconTargets}
      />
      {benefitIconTargets[0]
        ? createPortal(
            <HugeiconsIcon icon={MoneyReceiveFlow01Icon} aria-hidden />,
            benefitIconTargets[0]
          )
        : null}
      {benefitIconTargets[1]
        ? createPortal(<HugeiconsIcon icon={Knowledge02Icon} aria-hidden />, benefitIconTargets[1])
        : null}
    </>
  )
}
