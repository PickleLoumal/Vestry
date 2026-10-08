import { useEffect, useState } from 'react'
import macAppIconUrl from '../../../../desktop/build/icon.png'

const downloadOpensAt = Date.parse('2026-10-08T14:30:00+08:00')

export function InvitationMacDownload() {
  const [remainingSeconds, setRemainingSeconds] = useState(() =>
    Math.max(0, Math.ceil((downloadOpensAt - Date.now()) / 1000))
  )
  const downloadAvailable = remainingSeconds === 0
  const countdown = [
    Math.floor(remainingSeconds / 3600),
    Math.floor((remainingSeconds % 3600) / 60),
    remainingSeconds % 60,
  ]
    .map((value) => String(value).padStart(2, '0'))
    .join(':')
  const [download, setDownload] = useState({
    url: 'https://github.com/PickleLoumal/Vestry-Releases/releases/download/v0.2.95/Vestry-0.2.95-arm64.dmg',
    version: '0.2.95',
  })
  useEffect(() => {
    let timeout: number | undefined
    const updateCountdown = () => {
      window.clearTimeout(timeout)
      const remainingMs = Math.max(0, downloadOpensAt - Date.now())
      setRemainingSeconds(Math.ceil(remainingMs / 1000))
      if (remainingMs > 0) {
        timeout = window.setTimeout(updateCountdown, Math.min(1000, remainingMs))
      }
    }
    updateCountdown()
    window.addEventListener('focus', updateCountdown)
    return () => {
      window.clearTimeout(timeout)
      window.removeEventListener('focus', updateCountdown)
    }
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    const refresh = () => {
      void fetch(
        'https://api.github.com/repos/PickleLoumal/Vestry-Releases/releases?per_page=100',
        {
          signal: controller.signal,
          cache: 'no-store',
        }
      )
        .then(async (response) => {
          if (!response.ok) return
          const releases: {
            draft: boolean
            published_at: string
            assets: { name: string; browser_download_url: string }[]
          }[] = await response.json()
          const dmg = releases
            .filter((release) => !release.draft)
            .sort((a, b) => Date.parse(b.published_at) - Date.parse(a.published_at))
            .flatMap((release) => release.assets)
            .find((asset) => asset.name.endsWith('-arm64.dmg'))
          if (dmg && !controller.signal.aborted) {
            const version = /^Vestry-(.+)-arm64\.dmg$/.exec(dmg.name)?.[1]
            if (version) setDownload({ url: dmg.browser_download_url, version })
          }
        })
        .catch(() => {})
    }
    refresh()
    const interval = window.setInterval(refresh, 60_000)
    window.addEventListener('focus', refresh)
    return () => {
      controller.abort()
      window.clearInterval(interval)
      window.removeEventListener('focus', refresh)
    }
  }, [])
  return (
    <div id="download" className="invitation-mac-download">
      <img src={macAppIconUrl} alt="Vestry for macOS" width={96} height={96} draggable={false} />
      <a
        href={downloadAvailable ? download.url : undefined}
        aria-disabled={downloadAvailable ? undefined : true}
        tabIndex={downloadAvailable ? undefined : -1}
        className="invitation-mac-download-button"
      >
        <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <path d="M17.05 12.54c.03 3.23 2.83 4.3 2.86 4.31-.02.08-.45 1.54-1.48 3.05-.9 1.3-1.83 2.6-3.3 2.63-1.44.03-1.91-.85-3.56-.85-1.64 0-2.16.82-3.52.88-1.42.05-2.5-1.41-3.4-2.7-1.85-2.68-3.26-7.57-1.36-10.87a5.28 5.28 0 0 1 4.46-2.72c1.4-.03 2.72.94 3.56.94.83 0 2.4-1.16 4.04-.99.69.03 2.63.28 3.88 2.11-.1.07-2.32 1.35-2.3 4.21ZM14.34 4.45c.75-.91 1.26-2.17 1.12-3.43-1.08.04-2.39.72-3.16 1.63-.69.8-1.29 2.08-1.13 3.31 1.2.09 2.42-.61 3.17-1.51Z" />
        </svg>
        {downloadAvailable ? (
          'Download for macOS'
        ) : (
          <>
            Download in <span className="invitation-mac-download-countdown">{countdown}</span>
          </>
        )}
        {downloadAvailable && (
          <span className="invitation-mac-download-version">{download.version}</span>
        )}
      </a>
    </div>
  )
}
