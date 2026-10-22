import { AttributeChip } from './AttributeChip'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
  VestrySelectionMenuSearchInput,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { useGSAP } from '@gsap/react'
import { HugeiconsIcon } from '@hugeicons/react'
import gsap from 'gsap'
import { type ReactNode, memo, useCallback, useMemo, useRef, useState } from 'react'

import { CurrencyFlag } from './CurrencyFlag'

const EMPTY_CURRENCY_CODES: string[] = []

const POPULAR_CURRENCIES = ['HKD', 'USD', 'EUR', 'GBP', 'JPY', 'CNY', 'SGD', 'AUD']

const currencyDisplayNames =
  typeof Intl !== 'undefined' && 'DisplayNames' in Intl
    ? new Intl.DisplayNames(['en'], { type: 'currency' })
    : null

gsap.registerPlugin(useGSAP)

type CurrencyPickerOption = {
  code: string
  name: string
  searchText: string
}

export interface CurrencyPickerProps {
  id: string
  value: string
  previousValue?: string
  currencyCodes: string[]
  userCurrencyCodes?: string[]
  disabled?: boolean
  readOnly?: boolean
  ariaInvalid?: boolean
  variant?: 'standalone' | 'embedded' | 'settings' | 'pill'
  /** Dashed outline for the pill variant (unconfirmed / prefill contexts). */
  dashed?: boolean
  ariaLabel?: string
  /** Overrides the trigger chrome (e.g. denser form rows next to other selects). */
  triggerClassName?: string
  /** Custom field content; selection, search and keyboard behavior stay shared. */
  trigger?: ReactNode
  /** Overrides the popover surface for constrained dialogs. */
  contentClassName?: string
  /** Overrides the scroll viewport height for constrained dialogs. */
  menuClassName?: string
  contentAlign?: 'start' | 'center' | 'end'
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

export function CurrencyPicker({
  id,
  value,
  previousValue,
  currencyCodes,
  userCurrencyCodes = EMPTY_CURRENCY_CODES,
  disabled = false,
  readOnly = false,
  ariaInvalid = false,
  variant = 'standalone',
  dashed = false,
  ariaLabel,
  triggerClassName,
  trigger,
  contentClassName,
  menuClassName,
  contentAlign,
  onValueChange,
}: CurrencyPickerProps) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const popoverContentRef = useRef<HTMLDivElement>(null)
  const normalizedValue = normalizeCurrencyCode(value)
  const selected =
    normalizedValue && currencyCodes.some((code) => normalizeCurrencyCode(code) === normalizedValue)
      ? { code: normalizedValue }
      : undefined
  useCurrencyPopoverMotion(popoverContentRef, open)
  const selectCurrency = useCallback((code: string) => {
    onValueChange(code)
    setOpen(false)
    setSearch('')
  }, [onValueChange])
  const compact = variant === 'pill'
  /** Embedded / settings menus stay denser than the standalone money-field picker. */
  const denseMenu = compact || variant === 'embedded' || variant === 'settings'

  return (
    <Popover
      open={open}
      onOpenChange={(nextOpen) => {
        setOpen(nextOpen)
        if (!nextOpen) setSearch('')
      }}
    >
      <PopoverTrigger asChild>
        {trigger ? (
          <button
            id={id}
            type="button"
            aria-label={ariaLabel ?? 'Currency'}
            aria-expanded={open}
            disabled={disabled || readOnly}
            className={triggerClassName}
          >
            {trigger}
          </button>
        ) : variant === 'standalone' ? (
          <Button
            id={id}
            type="button"
            variant="ghost"
            // biome-ignore lint/a11y/useSemanticElements: shadcn command combobox trigger uses button + popover + command pattern.
            role="combobox"
            aria-invalid={ariaInvalid || undefined}
            aria-expanded={open}
            disabled={disabled}
            data-currency-picker
            className="h-16 w-full justify-between rounded-[18px] supports-[corner-shape:squircle]:rounded-[calc(18px*1.8)] border border-border-soft bg-background px-4 text-left shadow-[0_18px_45px_-34px_rgba(24,24,27,calc(0.45*var(--shadow-strength)))] transition hover:bg-surface-soft/70 disabled:opacity-50"
          >
            <span className="flex min-w-0 items-center gap-3 rounded-[16px] bg-surface-soft px-3 py-2 ring-1 ring-black/[0.02]">
              <CurrencyFlag appearance="picker" key={selected?.code ?? normalizedValue} code={normalizedValue} />
              <span className="truncate text-[16px] font-semibold tracking-[-0.02em] text-foreground">
                {selected ? selected.code : 'Select Currency'}
              </span>
            </span>
            <span className="ml-4 shrink-0 text-[28px] font-light leading-none tracking-[-0.08em] text-disabled">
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
            aria-invalid={ariaInvalid || undefined}
            aria-expanded={open}
            aria-readonly={readOnly || undefined}
            disabled={disabled || readOnly}
            data-currency-picker
            className={cn(
              'h-10 w-auto min-w-0 shrink-0 justify-start gap-2 rounded-full bg-surface-soft px-3 py-0 text-left shadow-none ring-1 ring-black/[0.02] hover:bg-muted/70 disabled:opacity-50',
              readOnly && 'disabled:cursor-default disabled:opacity-100'
            )}
          >
            <CurrencyFlag
              appearance="picker"
              key={selected?.code ?? normalizedValue}
              code={normalizedValue}
              variant="small"
              className="size-4"
            />
            <span className="truncate text-[14px] font-semibold tracking-[-0.02em] text-foreground">
              {selected ? selected.code : 'Select Currency'}
            </span>
          </Button>
        ) : variant === 'pill' ? (
          <AttributeChip
            id={id}
            label="Currency"
            value={selected?.code ?? normalizedValue}
            open={open}
            role="combobox"
            aria-label={ariaLabel ?? 'Currency'}
            aria-invalid={ariaInvalid || undefined}
            aria-expanded={open}
            aria-readonly={readOnly || undefined}
            disabled={disabled || readOnly}
            data-currency-picker
            className={cn(
              dashed && 'border border-dashed border-border-strong shadow-none hover:border-subtle',
              readOnly && 'disabled:cursor-default disabled:opacity-100',
              triggerClassName
            )}
          >
            <CurrencyFlag
              appearance="picker"
              key={selected?.code ?? normalizedValue}
              code={normalizedValue}
              variant="small"
              className="size-3.5 shrink-0"
            />
            {previousValue ? (
              <del
                title={previousValue}
                className="min-w-0 truncate text-subtle decoration-disabled"
              >
                {previousValue}
              </del>
            ) : null}
            <span className={cn('whitespace-nowrap', selected && 'font-medium text-strong')}>
              {selected ? selected.code : 'Add currency'}
            </span>
          </AttributeChip>
        ) : (
          <Button
            id={id}
            type="button"
            variant="ghost"
            // biome-ignore lint/a11y/useSemanticElements: shadcn command combobox trigger uses button + popover + command pattern.
            role="combobox"
            aria-label={ariaLabel ?? 'Reporting currency'}
            aria-invalid={ariaInvalid || undefined}
            aria-expanded={open}
            disabled={disabled}
            data-currency-picker
            className={cn(
              'h-10 min-w-[9.25rem] shrink-0 justify-between gap-3 rounded-xl supports-[corner-shape:squircle]:rounded-[calc(var(--radius-xl)*1.8)] border border-border bg-background px-3 text-left shadow-none hover:bg-surface-soft disabled:opacity-50',
              triggerClassName
            )}
          >
            <span
              className={cn('flex min-w-0 items-center', triggerClassName ? 'gap-2' : 'gap-2.5')}
            >
              <CurrencyFlag
              appearance="picker"
                key={selected?.code ?? normalizedValue}
                code={normalizedValue}
                variant={triggerClassName ? 'small' : 'default'}
                className={triggerClassName ? 'size-4' : 'size-5'}
              />
              {selected ? (
                <span
                  className={cn(
                    'whitespace-nowrap font-medium text-foreground',
                    triggerClassName ? 'text-[13px] leading-none' : 'text-sm'
                  )}
                >
                  {selected.code}
                </span>
              ) : (
                <span
                  className={cn(
                    'truncate font-medium text-foreground',
                    triggerClassName ? 'text-[13px] leading-none' : 'text-sm'
                  )}
                >
                  Select currency
                </span>
              )}
            </span>
            <HugeiconsIcon
              icon={ArrowDown01Icon}
              size={triggerClassName ? 13 : 14}
              strokeWidth={1.7}
              className="shrink-0 text-muted-foreground"
              aria-hidden
            />
          </Button>
        )}
      </PopoverTrigger>
      <VestrySelectionMenuContent
        ref={popoverContentRef}
        align={contentAlign ?? (variant === 'settings' ? 'end' : 'start')}
        sideOffset={denseMenu ? 6 : 12}
        onWheelCapture={(event) => event.stopPropagation()}
        onTouchMoveCapture={(event) => event.stopPropagation()}
        className={cn(
          'overflow-hidden',
          compact
            ? 'w-56'
            : denseMenu
              ? 'w-[min(18rem,calc(100vw-2rem))]'
              : 'w-[min(34rem,var(--radix-popover-trigger-width))]',
          contentClassName
        )}
      >
        <div
          className={cn(
            'flex max-h-[min(24rem,var(--radix-popover-content-available-height,24rem))] flex-col',
            menuClassName
          )}
        >
          <VestrySelectionMenuSearchInput
            autoFocus
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder={denseMenu ? 'Search currency' : 'Type a currency / country'}
            aria-label="Search currency"
          />
          <div
            data-currency-command-list
            className="-mx-3 min-h-0 flex-1 touch-pan-y overflow-y-auto overscroll-contain px-3 scrollbar-hide"
          >
            <CurrencyOptions
              currencyCodes={currencyCodes}
              userCurrencyCodes={userCurrencyCodes}
              normalizedValue={normalizedValue}
              search={search}
              onSelect={selectCurrency}
            />
          </div>
        </div>
      </VestrySelectionMenuContent>
    </Popover>
  )
}

// Radix mounts this child with its content and retains it through the exit animation.
// Closed triggers do not need a localized catalog or hundreds of option elements.
function CurrencyOptions({
	currencyCodes,
	userCurrencyCodes,
	normalizedValue,
	search,
	onSelect,
}: {
	currencyCodes: string[];
	userCurrencyCodes: string[];
	normalizedValue: string;
	search: string;
	onSelect: (code: string) => void;
}) {
	const options = useMemo<CurrencyPickerOption[]>(() => {
		const seen = new Set<string>();
		return currencyCodes.flatMap((rawCode) => {
			const code = normalizeCurrencyCode(rawCode);
			if (!code || seen.has(code)) return [];
			seen.add(code);
			const name = getCurrencyName(code);
			return [{ code, name, searchText: `${code} ${name}`.toLocaleLowerCase() }];
		});
	}, [currencyCodes]);
	const normalizedUserCurrencyCodes = useMemo(
		() =>
			Array.from(
				new Set(userCurrencyCodes.map(normalizeCurrencyCode).filter(Boolean)),
			),
		[userCurrencyCodes],
	);
  const orderedOptions = useMemo(() => {
    const byCode = new Map(options.map(option => [option.code, option]))
    const userSet = new Set(normalizedUserCurrencyCodes)
    const preferred = [...normalizedUserCurrencyCodes, ...POPULAR_CURRENCIES.filter(code => !userSet.has(code))]
    const hidden = new Set(preferred)
    return [...preferred.map(code => byCode.get(code)).filter((option): option is CurrencyPickerOption => Boolean(option)),
      ...options.filter(option => !hidden.has(option.code))]
  }, [options, normalizedUserCurrencyCodes])
	const normalizedSearch = search.trim().toLocaleLowerCase();
  const filteredOptions = useMemo(() => normalizedSearch
    ? orderedOptions.filter(option => option.searchText.includes(normalizedSearch))
    : orderedOptions, [orderedOptions, normalizedSearch]);


	return filteredOptions.length > 0 ? (
		filteredOptions.map(option => <CurrencyOptionRow key={option.code} option={option} selected={option.code === normalizedValue} onSelectCode={onSelect} />)
	) : (
		<p className="px-2 py-4 text-[12px] text-subtle">
			No matching ISO currency.
		</p>
	);
}

const CurrencyOptionRow = memo(function CurrencyOptionRow({option, selected, onSelectCode}: {
 option: CurrencyPickerOption; selected: boolean; onSelectCode: (code: string) => void
}) {
 const select = useCallback(() => onSelectCode(option.code), [onSelectCode, option.code])
 return (
		<VestrySelectionMenuOption
			key={option.code}
			aria-label={option.code}
			data-currency-option
			icon={
				<CurrencyFlag
					appearance="picker"
					code={option.code}
					variant="small"
					className="size-4"
				/>
			}
			label={
				<span className="flex min-w-0 items-baseline gap-1.5">
					<span className="shrink-0 font-normal text-foreground">
						{option.code}
					</span>
					<span className="truncate text-[11px] text-subtle">
						{option.name}
					</span>
				</span>
			}
			selected={selected}
			onSelect={select}
		/>
	);
})
