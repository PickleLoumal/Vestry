import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import {
  Dialog,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
  VestrySelectionMenuSearchInput,
} from '@/components/ui/vestry-selection-menu'
import { HugeiconsIcon } from '@hugeicons/react'
import { useEffect, useMemo, useState } from 'react'
import { findTimeZone } from 'react-timezone-map-select/dist/Util'
import WorldMap from 'react-timezone-map-select/dist/WorldMap'
import { getTimezoneDisplayParts } from './timezoneDisplay'

interface TimezoneMapSelectDialogProps {
  open: boolean
  value: string
  onOpenChange: (open: boolean) => void
  onValueChange: (timezone: string) => void
}

function timezoneNames(): string[] {
  let names: string[] = []
  try {
    if (typeof Intl !== 'undefined' && 'supportedValuesOf' in Intl) {
      names = (
        Intl as typeof Intl & { supportedValuesOf: (key: string) => string[] }
      ).supportedValuesOf('timeZone')
    }
  } catch {
    names = []
  }

  const canonical = new Set<string>()
  for (const name of names) {
    const timezone = findTimeZone(name)
    if (timezone) canonical.add(timezone.name)
  }
  return [...canonical].sort(
    (left, right) => {
      const leftDisplay = getTimezoneDisplayParts(left)
      const rightDisplay = getTimezoneDisplayParts(right)
      return (
        leftDisplay.location.localeCompare(rightDisplay.location, 'en', {
          sensitivity: 'base',
        }) || left.localeCompare(right, 'en', { sensitivity: 'base' })
      )
    }
  )
}

export function TimezoneMapSelectDialog({
  open,
  value,
  onOpenChange,
  onValueChange,
}: TimezoneMapSelectDialogProps) {
  const options = useMemo(timezoneNames, [])
  const [draftValue, setDraftValue] = useState(value)
  const [menuOpen, setMenuOpen] = useState(false)
  const [search, setSearch] = useState('')
  const normalizedSearch = search.trim().toLocaleLowerCase()
  const draftDisplay = getTimezoneDisplayParts(draftValue)
  const filteredOptions = useMemo(
    () =>
      normalizedSearch
        ? options.filter((name) => {
            const display = getTimezoneDisplayParts(name)
            return `${name} ${display.location} ${display.offset}`
              .toLocaleLowerCase()
              .includes(normalizedSearch)
          })
        : options,
    [normalizedSearch, options]
  )

  useEffect(() => {
    if (open) setDraftValue(findTimeZone(value)?.name ?? value)
  }, [open, value])

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <VestryLightDialogContent
        aria-describedby="timezone-map-description"
      >
        <DialogHeader className="px-5 pb-3 pt-5">
          <DialogTitle className="text-[14px] font-medium tracking-[-0.02em]">
            Select a new time zone
          </DialogTitle>
          <DialogDescription id="timezone-map-description" className="text-[13px]">
            Choose a city from the list or select its time zone on the world map.
          </DialogDescription>
        </DialogHeader>

        <div className="px-5 pb-4 pt-1">
          <Popover
            open={menuOpen}
            onOpenChange={(nextOpen) => {
              setMenuOpen(nextOpen)
              if (!nextOpen) setSearch('')
            }}
          >
            <PopoverTrigger asChild>
              <button
                type="button"
                aria-label="Closest city"
                className="flex h-8 w-full max-w-[320px] items-center justify-between gap-2 rounded-[9px] border border-border bg-background px-2.5 text-left text-[13px] text-foreground transition-colors hover:bg-surface-soft focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
              >
                <span className="flex min-w-0 items-center gap-2 leading-4">
                  <span className="shrink-0 tabular-nums text-subtle">
                    {draftDisplay.offset}
                  </span>
                  <span className="truncate">{draftDisplay.location}</span>
                </span>
                <HugeiconsIcon
                  icon={ArrowDown01Icon}
                  size={13}
                  strokeWidth={1.7}
                  className="shrink-0 text-subtle"
                  aria-hidden
                />
              </button>
            </PopoverTrigger>
            <VestrySelectionMenuContent
              align="start"
              side="bottom"
              sideOffset={6}
              className="w-[320px] max-w-[calc(100vw-2rem)] overflow-hidden pb-1 pt-1"
              onWheelCapture={(event) => event.stopPropagation()}
              onTouchMoveCapture={(event) => event.stopPropagation()}
            >
              <div className="flex max-h-[min(22rem,var(--radix-popover-content-available-height,22rem))] flex-col">
                <VestrySelectionMenuSearchInput
                  autoFocus
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Search city or time zone…"
                  aria-label="Search time zones"
                />
                <div className="-mx-3 min-h-0 flex-1 touch-pan-y overflow-y-auto overscroll-contain px-1 scrollbar-hide">
                  {filteredOptions.length > 0 ? (
                    filteredOptions.map((name) => {
                      const display = getTimezoneDisplayParts(name)
                      return (
                        <VestrySelectionMenuOption
                          key={name}
                          className="mx-0 w-full"
                          label={
                            <span className="flex min-w-0 items-center gap-1.5">
                              <span className="truncate">{display.location}</span>
                              <span className="shrink-0 text-[11px] text-subtle tabular-nums">
                                {display.offset}
                              </span>
                            </span>
                          }
                          selected={name === draftValue}
                          onSelect={() => {
                            setDraftValue(name)
                            setMenuOpen(false)
                            setSearch('')
                          }}
                        />
                      )
                    })
                  ) : (
                    <p className="px-2 py-3 text-[12px] text-subtle">No time zones found.</p>
                  )}
                </div>
              </div>
            </VestrySelectionMenuContent>
          </Popover>

          <div className="relative mt-3 overflow-hidden before:pointer-events-none before:absolute before:inset-y-0 before:left-0 before:z-10 before:w-6 before:bg-gradient-to-r before:from-background before:to-transparent after:pointer-events-none after:absolute after:inset-y-0 after:right-0 after:z-10 after:w-6 after:bg-gradient-to-l after:from-background after:to-transparent [&_svg]:ml-[-6%] [&_svg]:h-auto [&_svg]:w-[112%] [&_svg]:max-w-none">
            <WorldMap timeZoneName={draftValue} onChange={setDraftValue} />
          </div>
        </div>

        <DialogFooter className="gap-2 px-5 py-3 sm:space-x-0">
          <Button type="button" variant="outline" size="sm" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            type="button"
            size="sm"
            onClick={() => {
              onValueChange(draftValue)
              onOpenChange(false)
            }}
          >
            Use time zone
          </Button>
        </DialogFooter>
      </VestryLightDialogContent>
    </Dialog>
  )
}
