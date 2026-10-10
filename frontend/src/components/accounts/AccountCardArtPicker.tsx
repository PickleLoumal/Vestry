import { Button } from '@/components/ui/Button'
import { PaginationPill } from '@/components/ui/PaginationPill'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { Dialog, DialogDescription, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { FilterMailIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { motion, useReducedMotion } from 'framer-motion'
import { useEffect, useRef, useState } from 'react'
import { setAccountCardArt, useAccountCardArt } from './accountCardArt'
import {
  CARD_ARTWORK,
  type CardArtwork,
  cardArtworkRegion,
  cardArtworkUrl,
  filterCardArtwork,
} from './card-art/catalogue'
import { removeUploadedCardArtwork, uploadCardArtwork } from './card-art/uploads'

const PAGE_SIZE = 36
const countries = [...new Set(CARD_ARTWORK.map((art) => art.country).filter(Boolean))].sort(
  (a, b) => cardArtworkRegion(a).localeCompare(cardArtworkRegion(b))
)
const networks = [...new Set(CARD_ARTWORK.map((art) => art.network).filter(Boolean))].sort()

function CardFaceSourceTabs({ value }: { value: string }) {
  const reducedMotion = useReducedMotion()
  return (
    <TabsList
      aria-label="Card face source"
      className="relative h-10 rounded-none bg-transparent p-0"
    >
      {['gallery', 'upload'].map((source) => (
        <TabsTrigger
          key={source}
          value={source}
          className="group relative h-full w-16 rounded-none px-0 py-0 text-[13px] font-normal text-muted-foreground data-[state=active]:bg-transparent data-[state=active]:text-primary-ink data-[state=active]:shadow-none"
        >
          <span className="inline-flex h-7 items-center rounded-lg px-2.5 transition-colors duration-150 group-hover:bg-muted motion-reduce:transition-none">
            {source === 'gallery' ? 'Gallery' : 'Upload'}
          </span>
        </TabsTrigger>
      ))}
      <motion.span
        aria-hidden
        initial={false}
        animate={{ x: value === 'upload' ? '100%' : '0%' }}
        className="pointer-events-none absolute -bottom-px left-0 z-10 w-1/2 px-2.5"
        transition={{ duration: reducedMotion ? 0 : 0.16, ease: [0.22, 1, 0.36, 1] }}
      >
        <span className="block h-0.5 bg-primary" />
      </motion.span>
    </TabsList>
  )
}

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
        'min-w-0 rounded-xl p-2 text-left transition-colors hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-45',
        selected && 'bg-muted'
      )}
    >
      <div className="flex aspect-[1.586] items-center justify-center overflow-hidden rounded-lg bg-zinc-100">
        {failed ? (
          <span className="text-xs text-muted-foreground">Image unavailable</span>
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
      <div className="mt-0.5 truncate text-xs text-muted-foreground" title={art.issuer}>
        {art.issuer}
      </div>
    </button>
  )
}

function CardArtworkUploadIllustration({ expanded }: { expanded: boolean }) {
  const reducedMotion = useReducedMotion()
  return (
    <span
      aria-hidden
      data-card-upload-stack
      data-expanded={expanded}
      className="pointer-events-none relative block h-32 w-56"
    >
      {[-1, 1, 0].map((side) => (
        <motion.span
          key={side}
          initial={false}
          animate={{
            x: side * (expanded ? 44 : 28),
            y: side === 0 ? 14 : side === -1 ? (expanded ? -12 : -8) : expanded ? -20 : -16,
            rotate: side === 0 ? -3 : side === -1 ? (expanded ? -20 : -12) : expanded ? 14 : 8,
            scale: side === 0 ? 1 : 0.94,
          }}
          transition={
            reducedMotion ? { duration: 0 } : { type: 'spring', stiffness: 260, damping: 24 }
          }
          style={{ transformOrigin: '50% 50%', zIndex: side === 0 ? 3 : side === -1 ? 1 : 2 }}
          className="absolute top-1/2 left-1/2 -mt-10 -ml-16 aspect-[1.586] w-32 overflow-hidden rounded-[10px] border border-zinc-200/80 bg-gradient-to-br from-white to-zinc-100 shadow-[0_2px_4px_rgba(15,23,42,0.04),0_8px_16px_rgba(15,23,42,0.06)]"
        >
          <span className="absolute top-4 left-4 h-3 w-4 rounded-[3px] border border-zinc-300/50 bg-gradient-to-br from-zinc-100 to-zinc-200/60">
            <span className="absolute inset-x-0 top-1/2 h-px bg-zinc-300/50" />
            <span className="absolute inset-y-0 left-1/2 w-px bg-zinc-300/50" />
          </span>
          <span className="absolute top-4 right-4 h-1 w-5 rounded-full bg-zinc-200/80" />
          <span className="absolute bottom-4 left-4 flex gap-1.5">
            {[0, 1, 2, 3].map((segment) => (
              <span key={segment} className="h-0.5 w-3.5 rounded-full bg-zinc-300/70" />
            ))}
          </span>
        </motion.span>
      ))}
    </span>
  )
}

function CardArtworkUploadPanel({
  uploading,
  onUpload,
}: {
  uploading: boolean
  onUpload: (file: File) => void
}) {
  const fileInput = useRef<HTMLInputElement>(null)
  const dragDepth = useRef(0)
  const [dragging, setDragging] = useState(false)
  return (
    <TabsContent
      value="upload"
      className="mt-0 flex min-h-0 flex-1 flex-col items-center justify-center overflow-auto p-6"
      onPaste={(event) => {
        if (uploading) return
        const file = Array.from(event.clipboardData.files).find((file) =>
          file.type.startsWith('image/')
        )
        if (file) {
          event.preventDefault()
          onUpload(file)
        }
      }}
    >
      <input
        ref={fileInput}
        type="file"
        accept="image/png,image/jpeg,image/webp"
        aria-label="Upload card face"
        className="hidden"
        onChange={(event) => {
          const file = event.target.files?.[0]
          event.target.value = ''
          if (file) onUpload(file)
        }}
      />
      <button
        type="button"
        aria-label="Upload file"
        data-dragging={dragging || undefined}
        className={cn(
          'relative flex min-h-80 w-full max-w-md shrink-0 flex-col items-center justify-center rounded-3xl border border-border/70 bg-background px-6 py-8 text-muted-foreground shadow-[0_1px_4px_rgba(15,23,42,0.04),0_8px_28px_rgba(15,23,42,0.025)] transition-colors hover:bg-surface-soft/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30 disabled:pointer-events-none disabled:opacity-50',
          dragging &&
            'border-transparent bg-gradient-to-b from-[#587DBA]/[0.02] to-transparent hover:bg-background'
        )}
        disabled={uploading}
        onClick={() => fileInput.current?.click()}
        onDragEnter={(event) => {
          if (uploading || !Array.from(event.dataTransfer.types).includes('Files')) return
          event.preventDefault()
          dragDepth.current += 1
          setDragging(true)
        }}
        onDragOver={(event) => {
          if (uploading || !Array.from(event.dataTransfer.types).includes('Files')) return
          event.preventDefault()
          event.dataTransfer.dropEffect = 'copy'
        }}
        onDragLeave={() => {
          dragDepth.current = Math.max(0, dragDepth.current - 1)
          if (dragDepth.current === 0) setDragging(false)
        }}
        onDrop={(event) => {
          event.preventDefault()
          dragDepth.current = 0
          setDragging(false)
          if (uploading) return
          const file = event.dataTransfer.files[0]
          if (file) onUpload(file)
        }}
      >
        <span
          aria-hidden
          className="pointer-events-none absolute -inset-px rounded-[inherit] p-px transition-opacity duration-200"
          style={{
            background: 'linear-gradient(to bottom, rgb(88 125 186 / 0.25), rgb(88 125 186 / 0))',
            mask: 'linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)',
            maskComposite: 'exclude',
            opacity: dragging ? 1 : 0,
          }}
        />
        <CardArtworkUploadIllustration expanded={dragging} />
        <span className="mt-3 text-sm font-medium text-zinc-700" aria-live="polite">
          {uploading ? 'Uploading…' : dragging ? 'Drop image here' : 'Upload card face'}
        </span>
        <span className="mt-3 text-center text-[13px] leading-5 text-subtle">
          {dragging ? (
            'Release to use this image'
          ) : (
            <>
              Drag and drop your card image, or{' '}
              <span className="text-primary-ink/80">click to select.</span>
            </>
          )}
        </span>
        <span className="mt-1 text-xs text-subtle">PNG, JPG or WebP · Up to 10 MB</span>
      </button>
      <p className="mt-5 text-center text-[13px] text-subtle">
        or {/Mac|iPhone|iPad/.test(navigator.platform) ? '⌘+V' : 'Ctrl+V'} to paste an image
      </p>
    </TabsContent>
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
  const [tab, setTab] = useState('gallery')
  const [query, setQuery] = useState('')
  const [country, setCountry] = useState('')
  const [network, setNetwork] = useState('')
  const [filterOpen, setFilterOpen] = useState(false)
  const [filterCascade, setFilterCascade] = useState<'country' | 'network' | null>(null)
  const [page, setPage] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const uploadVersion = useRef(0)
  const scroll = useRef<HTMLDivElement>(null)
  useEffect(
    () => () => {
      uploadVersion.current += 1
    },
    []
  )
  const results = filterCardArtwork(query, country, network, value)
  const pages = Math.max(1, Math.ceil(results.length / PAGE_SIZE))
  const resetPage = () => {
    setPage(0)
    scroll.current?.scrollTo?.({ top: 0 })
  }
  const cancelUpload = () => {
    uploadVersion.current += 1
    setUploading(false)
  }
  const choose = (id: string | null) => {
    try {
      onChange(id)
      setOpen(false)
      cancelUpload()
      return true
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Unable to save your card design.')
      return false
    }
  }
  const upload = async (file: File) => {
    const version = ++uploadVersion.current
    setUploading(true)
    setError(null)
    try {
      const id = await uploadCardArtwork(file)
      if (version !== uploadVersion.current || !choose(id)) removeUploadedCardArtwork(id)
    } catch (cause) {
      if (version === uploadVersion.current) {
        setError(cause instanceof Error ? cause.message : 'Unable to upload your card image.')
      }
    } finally {
      if (version === uploadVersion.current) setUploading(false)
    }
  }
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        setError(null)
        if (!next) cancelUpload()
        else setTab('gallery')
      }}
    >
      <DialogTrigger asChild>
        <Button type="button" variant="ghost" size="sm" className="max-w-full text-zinc-500">
          Change card face
        </Button>
      </DialogTrigger>
      <VestryLightDialogContent className="flex h-[min(820px,90dvh)] flex-col text-foreground supports-[corner-shape:squircle]:rounded-[32.4px] supports-[corner-shape:squircle]:[corner-shape:squircle] sm:supports-[corner-shape:squircle]:rounded-[32.4px]">
        <DialogTitle className="sr-only">Card face</DialogTitle>
        <DialogDescription className="sr-only">
          Choose a card face from the gallery or upload your own image.
        </DialogDescription>
        <Tabs
          value={tab}
          onValueChange={(next) => {
            setTab(next)
            setError(null)
            setFilterOpen(false)
            setFilterCascade(null)
            cancelUpload()
          }}
          className="flex min-h-0 flex-1 flex-col"
        >
          <div className="flex shrink-0 items-center justify-between border-b border-border/60 px-6">
            <CardFaceSourceTabs value={tab} />
            {value && (
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="text-muted-foreground"
                onClick={() => choose(null)}
              >
                Remove
              </Button>
            )}
          </div>
          {error && (
            <p role="alert" className="px-6 pt-3 text-xs text-red-ink">
              {error}
            </p>
          )}
          <TabsContent value="gallery" className="mt-0 flex min-h-0 flex-1 flex-col">
            <div className="shrink-0 px-6 pt-4 pb-2">
              <div className="flex items-center gap-3">
                <VestrySearchInput
                  label="Search cards"
                  placeholder="Search cards or banks"
                  value={query}
                  onChange={(event) => {
                    setQuery(event.target.value)
                    resetPage()
                  }}
                  containerClassName="min-w-0 flex-1"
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
                        'inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-full border bg-background transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong',
                        country || network
                          ? 'border-border-strong text-foreground'
                          : 'border-border text-muted-foreground hover:bg-surface-soft hover:text-strong'
                      )}
                    >
                      <HugeiconsIcon
                        icon={FilterMailIcon}
                        size={14}
                        strokeWidth={1.8}
                        aria-hidden
                      />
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
                  <p className="py-12 text-center text-sm text-muted-foreground">No cards found.</p>
                )}
              </div>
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
          </TabsContent>
          <CardArtworkUploadPanel uploading={uploading} onUpload={(file) => void upload(file)} />
        </Tabs>
      </VestryLightDialogContent>
    </Dialog>
  )
}

export function AccountCardDesignControl({ accountId }: { accountId: string }) {
  const value = useAccountCardArt(accountId)
  return <AccountCardArtPicker value={value} onChange={(id) => setAccountCardArt(accountId, id)} />
}
