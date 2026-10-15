import { AppleLogoIcon } from '@/components/common/appleLogoIcon'
import { Button } from '@/components/ui/Button'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { pairingQrSyncPairingQrPost } from '@/shared/api/generated/endpoints/device-sync/device-sync'
import { isLocalAppMode } from '@/shared/api/runtime'
import { SmartPhone01Icon, TransactionIcon, Wifi01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useState } from 'react'

export default function MobilePage() {
  const { me } = useUserAuth()
  const [attempt, setAttempt] = useState(0)
  const [qr, setQr] = useState<{ actor: string; url: string } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const desktop = isLocalAppMode()
  const actor = me?.id

  // biome-ignore lint/correctness/useExhaustiveDependencies: attempt explicitly retries pairing.
  useEffect(() => {
    if (!desktop || !actor) return
    const controller = new AbortController()
    let objectUrl: string | undefined
    setQr(null)
    setError(null)
    pairingQrSyncPairingQrPost({ signal: controller.signal })
      .then((blob) => {
        if (controller.signal.aborted) return
        objectUrl = URL.createObjectURL(blob)
        setQr({ actor, url: objectUrl })
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setError('Unable to prepare your QR code. Check that Vestry is running and try again.')
        }
      })
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [actor, attempt, desktop])

  const qrUrl = qr?.actor === actor ? qr?.url : null

  return (
    <div className="h-full overflow-y-auto bg-background">
      <main className="mx-auto w-full max-w-3xl px-8 py-16 sm:px-12">
        <HugeiconsIcon icon={AppleLogoIcon} size={36} strokeWidth={1.5} aria-hidden="true" />
        <h1 className="mt-6 text-3xl font-medium tracking-tight">Pair with Mobile app</h1>
        <p className="mt-3 text-base text-muted-foreground">
          Keep your Vestry ledger with you, wherever you go.
        </p>
        <section
          className="mt-9 flex flex-col items-start gap-6 sm:flex-row sm:items-center"
          aria-label="Pair your iPhone"
        >
          <div className="relative isolate flex size-64 shrink-0 items-center justify-center overflow-hidden rounded-2xl bg-white p-2 supports-[corner-shape:squircle]:rounded-[calc(var(--radius-2xl)*1.8)] supports-[corner-shape:squircle]:[corner-shape:squircle]">
            {qrUrl ? (
              <img
                src={qrUrl}
                alt="Scan this QR code with Vestry on your iPhone to pair this computer"
                className="size-full object-contain"
              />
            ) : (
              <output className="px-5 text-center text-sm text-zinc-500" aria-live="polite">
                {!desktop
                  ? 'Open this page in the Vestry desktop app to pair your iPhone.'
                  : (error ?? 'Preparing your QR code…')}
              </output>
            )}
            <div className="absolute inset-0 z-10 flex select-none items-center justify-center bg-zinc-100/80 backdrop-blur-md dark:bg-black/40 [border-radius:inherit] supports-[corner-shape:squircle]:[corner-shape:inherit]">
              <span className="text-lg font-medium tracking-tight text-zinc-600 dark:text-zinc-100">
                Coming soon
              </span>
            </div>
          </div>
          <div className="space-y-3 text-sm">
            <h2 className="font-medium">Scan to connect</h2>
            <p className="text-muted-foreground">
              Open Vestry on your iPhone and scan this code from the computer pairing screen.
            </p>
            <p className="text-muted-foreground">
              Keep your iPhone and this computer on the same Wi-Fi, with Vestry running on your
              computer.
            </p>
            {error && (
              <Button variant="outline" size="sm" onClick={() => setAttempt((value) => value + 1)}>
                Try again
              </Button>
            )}
          </div>
        </section>
        <div className="mt-12 divide-y divide-border/60">
          {[
            {
              icon: SmartPhone01Icon,
              title: 'Your ledger, on your phone',
              description: 'See the accounts and transactions from your computer.',
            },
            {
              icon: TransactionIcon,
              title: 'Record on the go',
              description: 'Save transactions on your iPhone, even while you’re offline.',
            },
            {
              icon: Wifi01Icon,
              title: 'Sync when you’re back',
              description:
                'Your changes sync when both devices reconnect on the same local network.',
            },
          ].map(({ icon, title, description }) => (
            <div key={title} className="flex items-center gap-5 py-5">
              <HugeiconsIcon
                icon={icon}
                size={23}
                strokeWidth={1.5}
                className="shrink-0 text-muted-foreground"
                aria-hidden="true"
              />
              <div>
                <h2 className="text-sm font-medium">{title}</h2>
                <p className="mt-1 text-sm text-muted-foreground">{description}</p>
              </div>
            </div>
          ))}
        </div>
      </main>
    </div>
  )
}
