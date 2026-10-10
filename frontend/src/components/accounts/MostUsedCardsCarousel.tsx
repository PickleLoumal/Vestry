import { ArrowLeft01Icon, ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import type { AccountResponse } from '@/shared/api'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { AccountBalancePrivacy } from './AccountBalancePrivacy'
import { AccountCardDialog, type AccountCardSelection } from './AccountCardDialog'
import { AccountCardInteractive } from './AccountCardInteractive'
import { AccountCardNumberCharacters } from './AccountCardNumberCharacters'
import { resolveCardNetwork } from './cardNetwork'
import '@/components/ui/horizontal-scroll-fade.css'

export function selectMostUsedCards(accounts: AccountResponse[]): AccountResponse[] {
  return accounts
    .filter(
      (account) =>
        !account.archived_at &&
        !account.is_system &&
        account.purchase_count_90d != null &&
        (account.type === 'credit_card' ||
          resolveCardNetwork(account.card_network, account.name) !== 'generic')
    )
    .sort(
      (a, b) =>
        (b.purchase_count_90d ?? 0) - (a.purchase_count_90d ?? 0) ||
        (b.last_activity_date ?? '').localeCompare(a.last_activity_date ?? '') ||
        a.name.localeCompare(b.name) ||
        a.id.localeCompare(b.id)
    )
    .slice(0, 5)
}

/** The account-detail card face, arranged as a keyboard/trackpad-friendly shelf. */
export function MostUsedCardsCarousel({ accounts }: { accounts: AccountResponse[] }) {
  const cards = useMemo(() => selectMostUsedCards(accounts), [accounts])
  const viewport = useRef<HTMLUListElement>(null)
  const id = useId()
  const [edges, setEdges] = useState({ previous: false, next: false })
  const [selection, setSelection] = useState<AccountCardSelection | null>(null)
  const faces = useRef(new Map<string, HTMLDivElement>())
  const openDetails = (account: AccountResponse) => {
    const face = faces.current.get(account.id)
    setSelection({
      account,
      width: face?.getBoundingClientRect().width || 371,
      trigger: face?.closest('li')?.querySelector('button') ?? null,
    })
  }

  useEffect(() => {
    const element = viewport.current
    if (!element) return
    const measure = () => {
      const remaining = Math.max(0, element.scrollWidth - element.clientWidth - element.scrollLeft)
      const next = {
        previous: element.scrollLeft > 1,
        next: remaining > 1,
      }
      setEdges((current) => {
        if (current.previous === next.previous && current.next === next.next) return current
        return next
      })
    }
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    element.addEventListener('scroll', measure, { passive: true })
    measure()
    return () => {
      observer.disconnect()
      element.removeEventListener('scroll', measure)
    }
  }, [cards])

  const scroll = (direction: -1 | 1) => {
    const element = viewport.current
    if (!element) return
    const card = element.firstElementChild as HTMLElement | null
    element.scrollBy({ left: direction * ((card?.offsetWidth ?? 248) + 16) })
  }

  return (
    <>
      {cards.length > 0 ? (
        <section
          aria-labelledby={`${id}-title`}
          aria-roledescription="carousel"
          className="min-w-0"
        >
          <div className="flex items-center justify-between gap-4">
            <div className="flex items-baseline gap-3">
              <h2 id={`${id}-title`} className="vestry-type-normal">
                Most used cards
              </h2>
              <span className="vestry-type-small text-muted-foreground">Last 90 days</span>
            </div>
            {edges.previous || edges.next ? (
              <div className="flex items-center gap-1">
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Previous cards"
                  aria-controls={id}
                  disabled={!edges.previous}
                  onClick={() => scroll(-1)}
                >
                  <HugeiconsIcon icon={ArrowLeft01Icon} size={16} aria-hidden />
                </Button>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label="Next cards"
                  aria-controls={id}
                  disabled={!edges.next}
                  onClick={() => scroll(1)}
                >
                  <HugeiconsIcon icon={ArrowRight01Icon} size={16} aria-hidden />
                </Button>
              </div>
            ) : null}
          </div>
          <ul
            id={id}
            ref={viewport}
            aria-label="Most used cards"
            // biome-ignore lint/a11y/noNoninteractiveTabindex: Focusable horizontal scrollport supports keyboard scrolling without changing card link behavior.
            tabIndex={0}
            className="horizontal-scroll-fade-mask scrollbar-hide -mx-1 flex snap-x snap-mandatory gap-4 overflow-x-auto overscroll-x-contain scroll-smooth scroll-px-1 px-1 pb-3 pt-4 [--edge-fade-distance:4rem] motion-reduce:scroll-auto"
            onKeyDown={(event) => {
              if (event.target !== event.currentTarget) return
              if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
                event.preventDefault()
                scroll(event.key === 'ArrowLeft' ? -1 : 1)
              } else if (event.key === 'Home' || event.key === 'End') {
                event.preventDefault()
                viewport.current?.scrollTo({
                  left: event.key === 'Home' ? 0 : viewport.current.scrollWidth,
                })
              }
            }}
          >
            {cards.map((account) => (
              <li key={account.id} className="w-[350px] min-w-0 shrink-0 snap-start">
                <div
                  ref={(element) => {
                    if (element) faces.current.set(account.id, element)
                    else faces.current.delete(account.id)
                  }}
                >
                  <AccountCardInteractive
                    account={account}
                    expanded={false}
                    onExpandedChange={() => openDetails(account)}
                    onOpenDetails={() => openDetails(account)}
                    artworkOnly
                  />
                </div>
                <div className="mt-3 space-y-2 px-1 text-foreground [container-type:inline-size]">
                  <div className="flex min-w-0 items-baseline justify-between gap-3">
                    <button
                      type="button"
                      aria-label={`Open card ${account.name}`}
                      aria-haspopup="dialog"
                      aria-expanded={selection?.account.id === account.id}
                      onClick={() => openDetails(account)}
                      className="vestry-type-normal min-w-0 truncate text-left focus-visible:outline-2 focus-visible:outline-offset-4"
                    >
                      {account.name}
                    </button>
                    <span className="vestry-type-small shrink-0 whitespace-nowrap text-muted-foreground">
                      <AccountCardNumberCharacters value={`•••• ${account.card_last4 || '••••'}`} />
                    </span>
                  </div>
                  <AccountBalancePrivacy account={account} typography="kpi" />
                </div>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      <AccountCardDialog
        selection={selection}
        onClose={() => {
          if (!selection?.trigger?.isConnected) viewport.current?.focus()
          setSelection(null)
        }}
      />
    </>
  )
}
