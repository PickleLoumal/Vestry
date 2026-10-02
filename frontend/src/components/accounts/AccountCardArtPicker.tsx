import { Button } from '@/components/ui/Button'
import { PaginationPill } from '@/components/ui/PaginationPill'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { Dialog, DialogDescription, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { FilterMailIcon, RefreshIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useRef, useState } from 'react'
import { setAccountCardArt, useAccountCardArt } from './accountCardArt'
import {
  CARD_ARTWORK,
  type CardArtwork,
  cardArtworkRegion,
  cardArtworkUrl,
  filterCardArtwork,
} from './card-art/catalogue'

const PAGE_SIZE = 36
const countries = [...new Set(CARD_ARTWORK.map((art) => art.country).filter(Boolean))].sort(
  (a, b) => cardArtworkRegion(a).localeCompare(cardArtworkRegion(b))
)
const networks = [...new Set(CARD_ARTWORK.map((art) => art.network).filter(Boolean))].sort()

function ArtworkChoice({
  art,
  selected,
  onSelect,
}: {
  art: CardArtwork
  selected: boolean
  onSelect: () => void
}) {
  const [failed, setFailed] = useState(false)
  return (
    <button
      type="button"
      aria-pressed={selected}
      disabled={failed}
      onClick={onSelect}
      aria-label={`${art.name} · ${art.source || 'Card artwork'} · ${art.country}`}
      className={cn(
        'min-w-0 rounded-xl p-2 text-left transition-colors hover:bg-zinc-100 focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-45',
        selected && 'bg-zinc-100'
      )}
    >
      <div className="flex aspect-[1.586] items-center justify-center overflow-hidden rounded-lg bg-zinc-100">
        {failed ? (
          <span className="text-xs text-zinc-500">Image unavailable</span>
        ) : (
          <img
            src={cardArtworkUrl(art)}
            alt=""
            loading="lazy"
            decoding="async"
            draggable={false}
            className="size-full object-contain"
            onError={() => setFailed(true)}
          />
        )}
      </div>
      <div className="mt-2 truncate text-[13px] font-medium" title={art.name}>
        {art.name}
      </div>
      <div className="mt-0.5 truncate text-xs text-zinc-500" title={art.issuer}>
        {art.issuer}
      </div>
    </button>
  )
}

export function AccountCardArtPicker({
  value,
  onChange,
}: {
  value: string | null
  onChange: (id: string | null) => void
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [country, setCountry] = useState('')
  const [network, setNetwork] = useState('')
  const [filterOpen, setFilterOpen] = useState(false)
  const [filterCascade, setFilterCascade] = useState<'country' | 'network' | null>(null)
  const [page, setPage] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const scroll = useRef<HTMLDivElement>(null)
  const results = filterCardArtwork(query, country, network)
  const pages = Math.max(1, Math.ceil(results.length / PAGE_SIZE))
  const resetPage = () => {
    setPage(0)
    scroll.current?.scrollTo?.({ top: 0 })
  }
  const choose = (id: string | null) => {
    try {
      onChange(id)
      setOpen(false)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to save your card design.')
    }
  }
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        setError(null)
      }}
    >
      <DialogTrigger asChild>
        <Button type="button" variant="ghost" size="sm" className="max-w-full text-zinc-500">
          Change card face
        </Button>
      </DialogTrigger>
      <VestryLightDialogContent className="flex max-h-[min(820px,90dvh)] flex-col text-zinc-900 supports-[corner-shape:squircle]:rounded-[32.4px] supports-[corner-shape:squircle]:[corner-shape:squircle] sm:supports-[corner-shape:squircle]:rounded-[32.4px]">
        <div className="shrink-0 px-6 pt-5 pb-2">
          <div className="flex items-center gap-3">
            <DialogTitle className="shrink-0 text-base font-medium">Card face</DialogTitle>
            <VestrySearchInput
              label="Search cards"
              placeholder="Search cards or banks"
              value={query}
              onChange={(event) => {
                setQuery(event.target.value)
                resetPage()
              }}
              containerClassName="ml-auto min-w-0 max-w-72 flex-1"
              className="h-7"
            />
            <Popover
              open={filterOpen}
              onOpenChange={(next) => {
                setFilterOpen(next)
                if (!next) setFilterCascade(null)
              }}
            >
              <PopoverTrigger asChild>
                <button
                  type="button"
                  aria-label="Filter card faces"
                  title={
                    country || network
                      ? `Filter: ${country ? cardArtworkRegion(country) : 'All regions'} · ${network || 'All networks'}`
                      : 'Filter'
                  }
                  className={cn(
                    'inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full border bg-white transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-300',
                    country || network
                      ? 'border-zinc-300 text-zinc-900'
                      : 'border-zinc-200 text-zinc-500 hover:bg-zinc-50 hover:text-zinc-700'
                  )}
                >
                  <HugeiconsIcon icon={FilterMailIcon} size={14} strokeWidth={1.8} aria-hidden />
                </button>
              </PopoverTrigger>
              <VestrySelectionMenuContent
                align="end"
                sideOffset={8}
                className="w-[200px] overflow-visible pt-1 pb-1"
              >
                <div className="relative flex flex-col">
                  <VestrySelectionMenuNavRow
                    label="Region"
                    aria-label="Country or region"
                    value={country ? cardArtworkRegion(country) : 'All'}
                    active={filterCascade === 'country'}
                    onSelect={() =>
                      setFilterCascade(filterCascade === 'country' ? null : 'country')
                    }
                  />
                  <VestrySelectionMenuNavRow
                    label="Network"
                    aria-label="Card network"
                    value={network || 'All'}
                    active={filterCascade === 'network'}
                    onSelect={() =>
                      setFilterCascade(filterCascade === 'network' ? null : 'network')
                    }
                  />
                  {filterCascade && (
                    <VestrySelectionMenuCascade
                      side="right"
                      style={{ top: filterCascade === 'country' ? 0 : 32 }}
                    >
                      <VestrySelectionMenuLabel>
                        {filterCascade === 'country' ? 'Region' : 'Network'}
                      </VestrySelectionMenuLabel>
                      {[
                        {
                          value: '',
                          label: filterCascade === 'country' ? 'All regions' : 'All networks',
                        },
                        ...(filterCascade === 'country'
                          ? countries.map((code) => ({
                              value: code,
                              label: cardArtworkRegion(code),
                            }))
                          : networks.map((name) => ({ value: name, label: name }))),
                      ].map((option) => (
                        <VestrySelectionMenuOption
                          key={option.value}
                          label={option.label}
                          selected={
                            option.value === (filterCascade === 'country' ? country : network)
                          }
                          onSelect={() => {
                            if (filterCascade === 'country') setCountry(option.value)
                            else setNetwork(option.value)
                            resetPage()
                          }}
                        />
                      ))}
                    </VestrySelectionMenuCascade>
                  )}
                </div>
              </VestrySelectionMenuContent>
            </Popover>
          </div>
          <DialogDescription className="sr-only">Choose a card face.</DialogDescription>
          {error && (
            <p role="alert" className="mt-3 text-xs text-red-600">
              {error}
            </p>
          )}
        </div>
        <div className="relative flex min-h-0 flex-1 flex-col">
          <div
            ref={scroll}
            className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 pt-2 pb-20 scroll-pb-20 scrollbar-hide"
          >
            {results.length ? (
              <div className="grid grid-cols-2 gap-x-2 gap-y-4 sm:grid-cols-3">
                {results.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map((art) => (
                  <ArtworkChoice
                    key={art.id}
                    art={art}
                    selected={art.id === value}
                    onSelect={() => choose(art.id)}
                  />
                ))}
              </div>
            ) : (
              <p className="py-12 text-center text-sm text-zinc-500">No cards found.</p>
            )}
          </div>
          {value && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="absolute bottom-4 left-6 z-10 h-10 gap-2 rounded-full border-0 bg-white/95 px-4 text-[12px] text-zinc-700 shadow-[0_1px_2px_rgba(0,0,0,0.06),0_10px_30px_-12px_rgba(0,0,0,0.22)] backdrop-blur-xl focus-visible:bg-zinc-100 focus-visible:ring-0"
              onClick={() => choose(null)}
            >
              <HugeiconsIcon icon={RefreshIcon} size={14} aria-hidden />
              Reset
            </Button>
          )}
          <PaginationPill
            className="absolute bottom-4 right-6 z-10"
            page={page + 1}
            totalPages={pages}
            onPageChange={(next) => {
              setPage(next - 1)
              scroll.current?.scrollTo?.({ top: 0 })
            }}
          />
        </div>
      </VestryLightDialogContent>
    </Dialog>
  )
}

export function AccountCardDesignControl({ accountId }: { accountId: string }) {
  const value = useAccountCardArt(accountId)
  return <AccountCardArtPicker value={value} onChange={(id) => setAccountCardArt(accountId, id)} />
}
