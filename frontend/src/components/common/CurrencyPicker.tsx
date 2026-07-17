import { Button } from '@/components/ui/Button'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import { useGSAP } from '@gsap/react'
import {
  Tick02Icon,
} from '@hugeicons/core-free-icons'
import {
  ArrowDown01Icon,
} from '@/components/common/sharpArrowIcons'
import { HugeiconsIcon } from '@hugeicons/react'
import gsap from 'gsap'
import { useMemo, useRef, useState } from 'react'

import { CurrencyFlag } from './CurrencyFlag'

const POPULAR_CURRENCIES = ['HKD', 'USD', 'EUR', 'GBP', 'JPY', 'CNY', 'SGD', 'AUD']

const currencyDisplayNames =
  typeof Intl !== 'undefined' && 'DisplayNames' in Intl
    ? new Intl.DisplayNames(['en'], { type: 'currency' })
    : null

gsap.registerPlugin(useGSAP)

type CurrencyPickerOption = {
  code: string
  name: string
}

export interface CurrencyPickerProps {
  id: string
  value: string
  currencyCodes: string[]
  userCurrencyCodes?: string[]
  disabled?: boolean
  variant?: 'standalone' | 'embedded' | 'settings' | 'pill'
  /** Dashed outline for the pill variant (unconfirmed / prefill contexts). */
  dashed?: boolean
  ariaLabel?: string
  onValueChange: (value: string) => void
}

function normalizeCurrencyCode(value: string): string {
  return value.trim().toUpperCase()
}

function getCurrencyName(code: string): string {
  return currencyDisplayNames?.of(code) ?? code
}

function useCurrencyPopoverMotion(rootRef: { current: HTMLDivElement | null }, open: boolean) {
  useGSAP(
    () => {
      if (!open) return
      const root = rootRef.current
      if (!root) return
      if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return

      const mm = gsap.matchMedia()

      mm.add(
        { reduceMotion: '(prefers-reduced-motion: reduce)' },
        (context) => {
          if (context.conditions?.reduceMotion) return

          const options = gsap.utils
            .toArray<HTMLElement>('[data-currency-option]', root)
            .slice(0, 18)

          const tween = gsap.from(options, {
            autoAlpha: 0,
            y: 5,
            scale: 0.992,
            duration: 0.22,
            ease: 'power2.out',
            stagger: 0.018,
            clearProps: 'all',
          })

          return () => tween.kill()
        },
        root
      )

      return () => mm.revert()
    },
    { dependencies: [open], revertOnUpdate: true }
  )
}

function CurrencyOptionRow({ option }: { option: CurrencyPickerOption }) {
  return (
    <div className="flex min-w-0 items-center gap-3">
      <CurrencyFlag code={option.code} />
      <span className="shrink-0 text-sm font-semibold tracking-[-0.02em] text-zinc-950">
        {option.code}
      </span>
      <span className="truncate text-sm text-zinc-500">{option.name}</span>
    </div>
  )
}

export function CurrencyPicker({
  id,
  value,
  currencyCodes,
  userCurrencyCodes = [],
  disabled = false,
  variant = 'standalone',
  dashed = false,
  ariaLabel,
  onValueChange,
}: CurrencyPickerProps) {
  const [open, setOpen] = useState(false)
  const popoverContentRef = useRef<HTMLDivElement>(null)
  const normalizedValue = normalizeCurrencyCode(value)
  const options = useMemo<CurrencyPickerOption[]>(() => {
    const seen = new Set<string>()
    return currencyCodes.flatMap((rawCode) => {
      const code = normalizeCurrencyCode(rawCode)
      if (!code || seen.has(code)) return []
      seen.add(code)
      return [{ code, name: getCurrencyName(code) }]
    })
  }, [currencyCodes])
  const selected = options.find((option) => option.code === normalizedValue)
  const normalizedUserCurrencyCodes = useMemo(
    () => Array.from(new Set(userCurrencyCodes.map(normalizeCurrencyCode).filter(Boolean))),
    [userCurrencyCodes]
  )
  const userCurrencySet = new Set(normalizedUserCurrencyCodes)
  const userCurrencyOptions = normalizedUserCurrencyCodes
    .map((code) => options.find((option) => option.code === code))
    .filter((option): option is CurrencyPickerOption => Boolean(option))
  const popularOptions = POPULAR_CURRENCIES.filter((code) => !userCurrencySet.has(code))
    .map((code) => options.find((option) => option.code === code))
    .filter((option): option is CurrencyPickerOption => Boolean(option))
  const hiddenFromAll = new Set([...normalizedUserCurrencyCodes, ...POPULAR_CURRENCIES])
  const allOptions = options.filter((option) => !hiddenFromAll.has(option.code))
  useCurrencyPopoverMotion(popoverContentRef, open)

  const renderOption = (option: CurrencyPickerOption) => (
    <CommandItem
      key={option.code}
      value={`${option.code} ${option.name}`}
      aria-label={option.code}
      data-currency-option
      className="h-14 rounded-xl px-3 transition-colors data-[selected='true']:bg-zinc-50 data-[selected=true]:bg-zinc-50"
      onSelect={() => {
        onValueChange(option.code)
        setOpen(false)
      }}
    >
      <CurrencyOptionRow option={option} />
      {option.code === normalizedValue ? (
        <span
          aria-label="Selected"
          className="ml-auto flex size-6 shrink-0 items-center justify-center rounded-full bg-zinc-100 text-zinc-500"
        >
          <HugeiconsIcon icon={Tick02Icon} size={14} strokeWidth={2.2} aria-hidden />
        </span>
      ) : null}
    </CommandItem>
  )

  const renderGroup = (heading: string, groupOptions: CurrencyPickerOption[], className = '') =>
    groupOptions.length > 0 ? (
      <CommandGroup
        heading={heading}
        className={cn(
          '[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:pb-2 [&_[cmdk-group-heading]]:pt-1 [&_[cmdk-group-heading]]:text-[13px] [&_[cmdk-group-heading]]:font-medium [&_[cmdk-group-heading]]:text-zinc-500',
          className
        )}
      >
        {groupOptions.map(renderOption)}
      </CommandGroup>
    ) : null

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        {variant === 'standalone' ? (
          <Button
            id={id}
            type="button"
            variant="ghost"
            // biome-ignore lint/a11y/useSemanticElements: shadcn command combobox trigger uses button + popover + command pattern.
            role="combobox"
            aria-expanded={open}
            disabled={disabled}
            data-currency-picker
            className="h-16 w-full justify-between rounded-[18px] border border-zinc-100 bg-white px-4 text-left shadow-[0_18px_45px_-34px_rgba(24,24,27,0.45)] transition hover:bg-zinc-50/70 disabled:opacity-50"
          >
            <span className="flex min-w-0 items-center gap-3 rounded-[16px] bg-zinc-50 px-3 py-2 ring-1 ring-black/[0.02]">
              <CurrencyFlag key={selected?.code ?? normalizedValue} code={normalizedValue} />
              <span className="truncate text-[16px] font-semibold tracking-[-0.02em] text-zinc-950">
                {selected ? selected.code : 'Select Currency'}
              </span>
            </span>
            <span className="ml-4 shrink-0 text-[28px] font-light leading-none tracking-[-0.08em] text-zinc-300">
              0,00{selected ? ` ${selected.code}` : ''}
            </span>
          </Button>
        ) : variant === 'embedded' ? (
          <Button
            id={id}
            type="button"
            variant="ghost"
            // biome-ignore lint/a11y/useSemanticElements: shadcn command combobox trigger uses button + popover + command pattern.
            role="combobox"
            aria-label={ariaLabel ?? 'Currency'}
            aria-expanded={open}
            disabled={disabled}
            data-currency-picker
            className="h-12 w-auto min-w-[6.75rem] shrink-0 justify-start gap-3 rounded-[16px] bg-zinc-50 px-3 py-2 text-left shadow-none ring-1 ring-black/[0.02] hover:bg-zinc-100/70 disabled:opacity-50"
          >
            <CurrencyFlag key={selected?.code ?? normalizedValue} code={normalizedValue} />
            <span className="truncate text-[16px] font-semibold tracking-[-0.02em] text-zinc-950">
              {selected ? selected.code : 'Select Currency'}
            </span>
          </Button>
        ) : variant === 'pill' ? (
          <Button
            id={id}
            type="button"
            variant="ghost"
            // biome-ignore lint/a11y/useSemanticElements: shadcn command combobox trigger uses button + popover + command pattern.
            role="combobox"
            aria-label={ariaLabel ?? 'Currency'}
            aria-expanded={open}
            disabled={disabled}
            data-currency-picker
            className={cn(
              'h-6 min-w-[4.5rem] shrink-0 justify-between gap-1.5 rounded-full bg-white px-2 py-0 text-left shadow-none hover:bg-zinc-50 disabled:opacity-50',
              dashed
                ? 'border border-dashed border-zinc-300 hover:border-zinc-400'
                : 'border-[0.5px] border-black/[0.08]'
            )}
          >
            <span className="flex min-w-0 items-center gap-1.5">
              <CurrencyFlag
                key={selected?.code ?? normalizedValue}
                code={normalizedValue}
                variant="small"
                className="size-3"
              />
              <span
                className={cn(
                  'whitespace-nowrap text-[11px] font-medium',
                  selected ? 'text-zinc-700' : 'text-zinc-500'
                )}
              >
                {selected ? selected.code : 'Add currency'}
              </span>
            </span>
            <HugeiconsIcon
              icon={ArrowDown01Icon}
              size={11}
              strokeWidth={1.7}
              className="shrink-0 text-zinc-400"
              aria-hidden
            />
          </Button>
        ) : (
          <Button
            id={id}
            type="button"
            variant="ghost"
            // biome-ignore lint/a11y/useSemanticElements: shadcn command combobox trigger uses button + popover + command pattern.
            role="combobox"
            aria-label="Reporting currency"
            aria-expanded={open}
            disabled={disabled}
            data-currency-picker
            className="h-10 min-w-[9.25rem] shrink-0 justify-between gap-3 rounded-xl border border-zinc-200 bg-white px-3 text-left shadow-none hover:bg-zinc-50 disabled:opacity-50"
          >
            <span className="flex min-w-0 items-center gap-2.5">
              <CurrencyFlag
                key={selected?.code ?? normalizedValue}
                code={normalizedValue}
                className="size-5"
              />
              {selected ? (
                <span className="whitespace-nowrap text-sm font-medium text-zinc-950">
                  {selected.code}
                </span>
              ) : (
                <span className="truncate text-sm font-medium text-zinc-950">Select currency</span>
              )}
            </span>
            <HugeiconsIcon
              icon={ArrowDown01Icon}
              size={14}
              strokeWidth={1.7}
              className="shrink-0 text-zinc-500"
              aria-hidden
            />
          </Button>
        )}
      </PopoverTrigger>
      <PopoverContent
        ref={popoverContentRef}
        align={variant === 'settings' ? 'end' : 'start'}
        sideOffset={12}
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
        className={cn(
          'rounded-[18px] border border-zinc-100 bg-white/98 p-4 shadow-[0_24px_70px_-38px_rgba(24,24,27,0.5)] backdrop-blur',
          variant === 'standalone'
            ? 'w-[min(34rem,var(--radix-popover-trigger-width))]'
            : variant === 'pill'
              ? 'w-72 p-2'
              : 'w-[min(34rem,calc(100vw-2rem))]'
        )}
      >
        <Command
          className="[&_[cmdk-input-wrapper]]:border-b-0"
          filter={(optionValue, search) =>
            optionValue.toLowerCase().includes(search.toLowerCase()) ? 1 : 0
          }
        >
          <CommandInput
            placeholder="Type a currency / country"
            className="h-12 text-[15px] placeholder:text-zinc-400"
          />
          <CommandList
            data-currency-command-list
            className="max-h-[26rem] touch-pan-y overscroll-contain pt-3"
          >
            <CommandEmpty>No matching ISO currency.</CommandEmpty>
            {renderGroup('Your currency', userCurrencyOptions)}
            {renderGroup('Popular currencies', popularOptions, 'mt-3')}
            {renderGroup('All currencies', allOptions, 'mt-3')}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  )
}
