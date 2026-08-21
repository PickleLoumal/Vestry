import { AccountNetworkMark } from '@/components/accounts/AccountNetworkMark'
import { CardNetworkLogo } from '@/components/accounts/CardNetworkLogo'
import { CurrencyPicker } from '@/components/common/CurrencyPicker'
import { ArrowLeft01Icon } from '@/components/common/sharpArrowIcons'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import currencyCodes from '@/shared/currency-codes.json'
import {
  ArrowDown01Icon,
  CheckmarkCircle01Icon,
  CheckmarkCircle02Icon,
  GitMergeIcon,
  InformationCircleIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, LayoutGroup, motion, useReducedMotion } from 'framer-motion'
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { CsvImportAccountsMergeBulkBar } from './CsvImportAccountsMergeBulkBar'
import { CsvImportConfirmPill, csvImportCountLabel } from './CsvImportConfirmPill'
import type {
  CsvImportAccountConfirmation,
  CsvImportCardNetwork,
  CsvImportEntityMatch,
  CsvImportSession,
} from './types'

/**
 * Merge choreography (Emil find-animation-opportunities gate):
 * occasional CSV setup → eligible; suck-in = spatial consistency (where the
 * absorbed cards went). Ghost slots drop right after suck finishes — no second
 * float/settle on the survivor or grid.
 */
const MERGE_EASE = [0.23, 1, 0.32, 1] as const
/** Suck-in duration (seconds). */
const MERGE_FADE_MS = 0.28
const MERGE_FADE_REDUCED_MS = 0.12
/**
 * Hold from merge start → slot drop. Must cover layout-measure + suck flight
 * (+160ms buffer); shorter and the ghost collapses mid-flight.
 */
const MERGE_HOLD_MS = Math.round(MERGE_FADE_MS * 1000) + 160
const MERGE_HOLD_REDUCED_MS = Math.round(MERGE_FADE_REDUCED_MS * 1000) + 80
const MERGE_SUCK_SCALE = 0.28
const MERGE_SETTLE_MS = 0.18
const MERGE_SETTLE_REDUCED_MS = 0.1

/** Grid reflow when vacated slots collapse — short ease, not a snap. */
const MERGE_LAYOUT_TRANSITION = {
  duration: 0.16,
  ease: MERGE_EASE,
} as const

type MergeHold = {
  targetSourceValue: string
  absorbedSourceValues: string[]
}

const CURRENCY_CODES = currencyCodes as string[]

const CARD_NETWORK_OPTIONS: Array<{ value: CsvImportCardNetwork; label: string }> = [
  { value: 'generic', label: 'Generic' },
  { value: 'visa', label: 'Visa' },
  { value: 'mastercard', label: 'Mastercard' },
  { value: 'amex', label: 'Amex' },
  { value: 'unionpay', label: 'UnionPay' },
  { value: 'jcb', label: 'JCB' },
]

interface AccountDraft {
  sourceValue: string
  proposalKey: string | null
  /** Existing ledger account this source maps to; when set the card is read-only. */
  linkedEntityId: string | null
  linkedEntityName: string | null
  name: string
  kind: 'asset' | 'liability' | 'credit_card'
  currency: string
  cardNetwork: CsvImportCardNetwork
  cardLast4: string
  statementDay: string
  paymentDueDay: string
  mergeKey: string | null
  mergeTargetSourceValue: string | null
}

function draftFromMatch(match: CsvImportEntityMatch, fallbackCurrency: string): AccountDraft {
  const linked = match.resolution === 'reuse' && Boolean(match.entity_id)
  return {
    sourceValue: match.source_value,
    proposalKey: match.proposal_key ?? null,
    linkedEntityId: linked ? (match.entity_id ?? null) : null,
    linkedEntityName: linked ? (match.entity_name ?? match.source_value) : null,
    name: match.entity_name?.trim() || match.source_value,
    kind:
      match.entity_type === 'credit_card'
        ? 'credit_card'
        : match.entity_type === 'liability'
          ? 'liability'
          : 'asset',
    // Prefer the per-account dominant currency inferred during analysis.
    currency: match.currency?.toUpperCase() || fallbackCurrency,
    cardNetwork: 'generic',
    cardLast4: '',
    statementDay: '',
    paymentDueDay: '',
    mergeKey: null,
    mergeTargetSourceValue: null,
  }
}

function buildDrafts(session: CsvImportSession): AccountDraft[] {
  const fallbackCurrency = session.mapping?.default_currency || session.currencies?.[0] || ''
  const seen = new Set<string>()
  const drafts: AccountDraft[] = []
  for (const match of session.account_matches ?? []) {
    if (seen.has(match.source_value)) continue
    seen.add(match.source_value)
    drafts.push(draftFromMatch(match, fallbackCurrency))
  }
  return drafts
}

function dayInRange(value: string): boolean {
  if (!value) return false
  const day = Number(value)
  return Number.isInteger(day) && day >= 1 && day <= 31
}

function draftIssue(draft: AccountDraft): string | null {
  if (draft.linkedEntityId) return null
  if (!draft.name.trim()) return 'Name this account before confirming.'
  if (draft.cardLast4 && !/^\d{4}$/.test(draft.cardLast4)) {
    return 'Card last 4 must be exactly four digits.'
  }
  if (draft.kind === 'credit_card') {
    if (draft.statementDay && !dayInRange(draft.statementDay)) {
      return 'Statement day must be between 1 and 31.'
    }
    if (draft.paymentDueDay && !dayInRange(draft.paymentDueDay)) {
      return 'Payment due day must be between 1 and 31.'
    }
  }
  return null
}

function canonicalDraftFor(draft: AccountDraft, drafts: AccountDraft[]): AccountDraft {
  if (!draft.mergeTargetSourceValue) return draft
  return drafts.find((candidate) => candidate.sourceValue === draft.mergeTargetSourceValue) ?? draft
}

function confirmationFromDraft(
  sourceDraft: AccountDraft,
  canonicalDraft: AccountDraft
): CsvImportAccountConfirmation {
  if (canonicalDraft.linkedEntityId) {
    return {
      source_value: sourceDraft.sourceValue,
      proposal_key: sourceDraft.proposalKey,
      merge_key: sourceDraft.mergeKey,
      entity_id: canonicalDraft.linkedEntityId,
    }
  }
  const credit = canonicalDraft.kind === 'credit_card'
  return {
    source_value: sourceDraft.sourceValue,
    proposal_key: sourceDraft.proposalKey,
    merge_key: sourceDraft.mergeKey,
    name: canonicalDraft.name.trim(),
    account_type: canonicalDraft.kind,
    currency: canonicalDraft.currency || null,
    card_network: credit || canonicalDraft.cardLast4 ? canonicalDraft.cardNetwork : null,
    card_last4: canonicalDraft.cardLast4 || null,
    statement_day:
      credit && canonicalDraft.statementDay ? Number(canonicalDraft.statementDay) : null,
    payment_due_day:
      credit && canonicalDraft.paymentDueDay ? Number(canonicalDraft.paymentDueDay) : null,
  }
}

/** Plain at rest; direct hover/focus reveals a white edit surface with a quiet ring. */
const EDITABLE_SURFACE =
  'rounded-md border border-transparent bg-transparent outline-none ' +
  'transition-[border-color,background-color,box-shadow] duration-150 ' +
  'hover:border-zinc-200 focus-visible:border-zinc-300 focus-visible:bg-white ' +
  'focus-visible:ring-2 focus-visible:ring-zinc-200 disabled:opacity-50'

/**
 * Card outer edge: shadow-as-border (no solid ring/border).
 * Layer 1 = 1px edge, layer 2 = lift, layer 3 = ambient depth.
 */
/**
 * Card width matches the original 2-col layout in max-w-3xl:
 * (48rem − 1rem gap) / 2 = 23.5rem. Do not stretch with the wider page.
 */
const ACCOUNT_CARD_SURFACE =
  'w-[23.5rem] shrink-0 rounded-2xl bg-white p-5 ' +
  'shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_-1px_rgba(0,0,0,0.06),0_2px_4px_0_rgba(0,0,0,0.04)] ' +
  'transition-[box-shadow,opacity] duration-150 ease-out'

const ACCOUNT_CARD_SURFACE_HOVER =
  'hover:shadow-[0_0_0_1px_rgba(0,0,0,0.07),0_6px_16px_-8px_rgba(0,0,0,0.14),0_14px_28px_-14px_rgba(0,0,0,0.1)]'

/** Selected elevation via shadow only — lift (y) is driven by motion so it
 *  doesn't fight framer's transform on merge exit / pulse. */
const ACCOUNT_CARD_SELECTED =
  'shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_8px_24px_-10px_rgba(0,0,0,0.18),0_18px_40px_-18px_rgba(0,0,0,0.14)]'

const ACCOUNT_CARD_SELECTED_HOVER =
  'hover:shadow-[0_0_0_1px_rgba(0,0,0,0.07),0_10px_28px_-10px_rgba(0,0,0,0.2),0_20px_44px_-18px_rgba(0,0,0,0.16)]'

/** Selected card lift (px). Driven by framer `y`, not CSS translate. */
const CARD_LIFT_SELECTED = -4

/** Nested controls must not toggle card selection when clicked. */
function isInteractiveCardTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false
  return Boolean(
    target.closest(
      'button, input, select, textarea, a, [role="radio"], [role="combobox"], [data-radix-popper-content-wrapper]'
    )
  )
}

function CardFieldLabel({ children }: { children: string }) {
  return <span className="block text-[10px] leading-4 text-zinc-400">{children}</span>
}

/** Field-adjacent validation mark — red info icon, detail in tooltip (no alert chrome). */
function FieldIssueIcon({ message }: { message: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          className="inline-flex size-4 shrink-0 items-center justify-center text-red-500 outline-none"
          aria-label={message}
        >
          <HugeiconsIcon
            icon={InformationCircleIcon}
            size={14}
            strokeWidth={1.8}
            className="size-3.5"
            aria-hidden
          />
        </button>
      </TooltipTrigger>
      <TooltipContent side="right" className="px-2 py-1 text-[11px] leading-4">
        {message}
      </TooltipContent>
    </Tooltip>
  )
}

function MergeUndoButton({ count, onUndo }: { count: number; onUndo: () => void }) {
  return (
    <button
      type="button"
      onClick={onUndo}
      aria-label={`Undo merge of ${count} CSV sources`}
      className={cn(
        'inline-flex h-6 items-center gap-1 rounded-full border-[0.5px] border-black/[0.08]',
        'bg-white px-2 text-[11px]',
        'transition-colors hover:bg-zinc-50'
      )}
    >
      <HugeiconsIcon
        icon={GitMergeIcon}
        size={11}
        strokeWidth={1.8}
        className="size-[11px] shrink-0 text-[#8745FF]"
        aria-hidden
      />
      <span className="tabular-nums text-zinc-500">{count}</span>
    </button>
  )
}

function cardLiftY({
  reduceMotion,
  absorbing,
  dimmed,
  selected,
}: {
  reduceMotion: boolean
  absorbing: boolean
  dimmed: boolean
  selected: boolean
}): number {
  // Keep selected lift through merge hold — drop only when selection clears
  // at slot-collapse (otherwise cards "fall" before suck finishes).
  if (reduceMotion || absorbing || dimmed) return 0
  return selected ? CARD_LIFT_SELECTED : 0
}

/**
 * Fly absorbed card toward the merge target (transform + opacity only).
 * Layout slot stays put — transforms don't affect grid flow.
 */
function useMergeAbsorbFlight(
  absorbingTarget: string | null,
  getCardElement: (sourceValue: string) => HTMLElement | undefined,
  reduceMotion: boolean
) {
  const nodeRef = useRef<HTMLLIElement | null>(null)
  const [delta, setDelta] = useState<{ x: number; y: number } | null>(null)

  useLayoutEffect(() => {
    if (!absorbingTarget) {
      setDelta(null)
      return
    }
    if (reduceMotion) {
      setDelta({ x: 0, y: 0 })
      return
    }
    const self = nodeRef.current
    const target = getCardElement(absorbingTarget)
    if (!self || !target) return
    const s = self.getBoundingClientRect()
    const t = target.getBoundingClientRect()
    setDelta({
      x: t.left + t.width / 2 - (s.left + s.width / 2),
      y: t.top + t.height / 2 - (s.top + s.height / 2),
    })
  }, [absorbingTarget, getCardElement, reduceMotion])

  const setNodeRef = useCallback((el: HTMLLIElement | null) => {
    nodeRef.current = el
  }, [])

  const absorbing = Boolean(absorbingTarget)
  if (!absorbing) {
    return { setNodeRef, absorbing: false as const, animate: null }
  }

  // Absorbing cards stay selected (elevated) through the hold; rect math already
  // includes that lift, so end `y` is lift + screen delta — never snap via y:0.
  const liftY = CARD_LIFT_SELECTED

  if (reduceMotion) {
    return {
      setNodeRef,
      absorbing: true as const,
      animate: {
        opacity: 0,
        x: 0,
        y: liftY,
        scale: 1,
        transition: { duration: MERGE_FADE_REDUCED_MS, ease: MERGE_EASE },
      },
    }
  }

  if (!delta) {
    return {
      setNodeRef,
      absorbing: true as const,
      animate: { opacity: 1, x: 0, y: liftY, scale: 1, transition: { duration: 0 } },
    }
  }

  return {
    setNodeRef,
    absorbing: true as const,
    animate: {
      x: delta.x,
      y: liftY + delta.y,
      scale: MERGE_SUCK_SCALE,
      opacity: 0,
      transition: { duration: MERGE_FADE_MS, ease: MERGE_EASE },
    },
  }
}

const ACCOUNT_TYPE_OPTIONS = [
  { value: 'asset' as const, label: 'Asset' },
  { value: 'liability' as const, label: 'Liability' },
  { value: 'credit_card' as const, label: 'Credit card' },
]

/** Account type: solid pill + Vestry selection menu (same language as CSV row type). */
function AccountTypeSelect({
  sourceValue,
  value,
  pending,
  onChange,
}: {
  sourceValue: string
  value: AccountDraft['kind']
  pending: boolean
  onChange: (kind: AccountDraft['kind']) => void
}) {
  const [open, setOpen] = useState(false)
  const displayLabel =
    ACCOUNT_TYPE_OPTIONS.find((option) => option.value === value)?.label ?? 'Asset'

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={pending}
          aria-label={`Account type for ${sourceValue}`}
          aria-expanded={open}
          className={cn(
            'inline-flex h-6 shrink-0 items-center gap-1 rounded-full bg-white py-0 pl-2.5 pr-2',
            'text-[12px] font-medium text-zinc-700 outline-none',
            'border-[0.5px] border-black/[0.08]',
            'transition-[border-color,background-color,color] duration-150',
            'hover:bg-zinc-50 focus-visible:ring-2 focus-visible:ring-zinc-200',
            'disabled:pointer-events-none disabled:opacity-40'
          )}
        >
          <span className="whitespace-nowrap">{displayLabel}</span>
          <HugeiconsIcon
            icon={ArrowDown01Icon}
            size={11}
            strokeWidth={1.7}
            className="shrink-0 text-zinc-700"
            aria-hidden
          />
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="start"
        side="bottom"
        sideOffset={8}
        aria-label={`Choose account type for ${sourceValue}`}
        className="w-[174px] pt-1 pb-1"
      >
        {ACCOUNT_TYPE_OPTIONS.map((option) => (
          <VestrySelectionMenuOption
            key={option.value}
            label={option.label}
            selected={option.value === value}
            onSelect={() => {
              onChange(option.value)
              setOpen(false)
            }}
          />
        ))}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

function networkLogoClassName(network: CsvImportCardNetwork): string {
  // Amex/JCB wordmarks sit small in their viewBox — give them more height than Visa/MC.
  if (network === 'visa') return 'h-3'
  if (network === 'amex' || network === 'jcb') return 'h-5'
  return 'h-4'
}

/** Card network: pill + Vestry selection menu (same language as account type / CSV row type). */
function CardNetworkControl({
  id,
  value,
  sourceValue,
  pending,
  onChange,
}: {
  id: string
  value: CsvImportCardNetwork
  sourceValue: string
  pending: boolean
  onChange: (network: CsvImportCardNetwork) => void
}) {
  const [open, setOpen] = useState(false)
  const unset = value === 'generic'
  const hasLogo =
    value === 'visa' ||
    value === 'mastercard' ||
    value === 'amex' ||
    value === 'unionpay' ||
    value === 'jcb'
  const displayLabel =
    CARD_NETWORK_OPTIONS.find((option) => option.value === value)?.label ?? 'Network'

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          id={id}
          type="button"
          disabled={pending}
          aria-label={`Card network for ${sourceValue}`}
          aria-expanded={open}
          className={cn(
            'inline-flex h-6 shrink-0 items-center gap-1 rounded-full bg-white py-0 pl-2.5 pr-2',
            'text-[12px] font-medium outline-none',
            'transition-[border-color,background-color,color] duration-150',
            'focus-visible:ring-2 focus-visible:ring-zinc-200',
            'disabled:pointer-events-none disabled:opacity-40',
            unset
              ? 'border border-dashed border-zinc-300 text-zinc-500 hover:border-zinc-400'
              : 'border-[0.5px] border-black/[0.08] text-zinc-700 hover:bg-zinc-50'
          )}
        >
          {hasLogo ? (
            <CardNetworkLogo
              network={value}
              tone="brand"
              className={cn('shrink-0 object-contain', networkLogoClassName(value))}
            />
          ) : (
            <span className="whitespace-nowrap">{unset ? 'Network' : displayLabel}</span>
          )}
          <HugeiconsIcon
            icon={ArrowDown01Icon}
            size={11}
            strokeWidth={1.7}
            className={cn('shrink-0', unset ? 'text-zinc-500' : 'text-zinc-700')}
            aria-hidden
          />
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent
        align="end"
        side="bottom"
        sideOffset={8}
        aria-label={`Choose card network for ${sourceValue}`}
        className="w-[174px] pt-1 pb-1"
      >
        {CARD_NETWORK_OPTIONS.map((option) => (
          <VestrySelectionMenuOption
            key={option.value}
            icon={
              <AccountNetworkMark
                account={{ name: option.label, card_network: option.value }}
                muted
                iconSize={15}
                className={
                  option.value === 'generic' ? undefined : networkLogoClassName(option.value)
                }
              />
            }
            label={option.label}
            selected={option.value === value}
            onSelect={() => {
              onChange(option.value)
              setOpen(false)
            }}
          />
        ))}
      </VestrySelectionMenuContent>
    </Popover>
  )
}

function InlineDayInput({
  id,
  value,
  placeholder,
  ariaLabel,
  pending,
  onChange,
}: {
  id: string
  value: string
  placeholder: string
  ariaLabel: string
  pending: boolean
  onChange: (value: string) => void
}) {
  return (
    <input
      id={id}
      type="text"
      inputMode="numeric"
      maxLength={2}
      value={value}
      placeholder={placeholder}
      disabled={pending}
      aria-label={ariaLabel}
      onChange={(event) => onChange(event.target.value.replace(/\D/g, ''))}
      className={cn(
        'h-5 w-10 rounded-full bg-white px-2 text-center text-[11px] leading-none tabular-nums',
        'text-zinc-700 placeholder:text-zinc-400 outline-none',
        'transition-[border-color,background-color,box-shadow] duration-150',
        'disabled:opacity-50 focus-visible:ring-2 focus-visible:ring-zinc-200',
        value
          ? 'border border-solid border-zinc-300 hover:border-zinc-400 focus-visible:border-zinc-400'
          : 'border border-dashed border-zinc-300 hover:border-zinc-400 focus-visible:border-solid'
      )}
    />
  )
}

function LinkedAccountCard({
  draft,
  pending,
  selected,
  selectionActive,
  mergeHolding,
  absorbingTarget,
  reduceMotion,
  mergedSourceCount,
  painting,
  registerCardElement,
  getCardElement,
  onPaintStart,
  onPaintEnter,
  onUndoMerge,
}: {
  draft: AccountDraft
  pending: boolean
  selected: boolean
  selectionActive: boolean
  mergeHolding: boolean
  painting: boolean
  absorbingTarget: string | null
  reduceMotion: boolean
  mergedSourceCount: number
  registerCardElement: (sourceValue: string, el: HTMLElement | null) => void
  getCardElement: (sourceValue: string) => HTMLElement | undefined
  onPaintStart: () => void
  onPaintEnter: () => void
  onUndoMerge: () => void
}) {
  const flight = useMergeAbsorbFlight(absorbingTarget, getCardElement, reduceMotion)
  const dimmed = selectionActive && !selected
  const bindRef = (el: HTMLLIElement | null) => {
    flight.setNodeRef(el)
    registerCardElement(draft.sourceValue, flight.absorbing ? null : el)
  }

  return (
    <motion.li
      ref={bindRef}
      layout={reduceMotion || mergeHolding || flight.absorbing ? false : 'position'}
      initial={false}
      animate={
        flight.animate ?? {
          y: cardLiftY({
            reduceMotion,
            absorbing: flight.absorbing,
            dimmed,
            selected,
          }),
        }
      }
      transition={
        flight.animate
          ? undefined
          : {
              layout: reduceMotion ? { duration: 0 } : { ...MERGE_LAYOUT_TRANSITION },
              y: {
                duration: reduceMotion ? MERGE_SETTLE_REDUCED_MS : MERGE_SETTLE_MS,
                ease: MERGE_EASE,
              },
            }
      }
      exit={{ opacity: 0, transition: { duration: 0 } }}
      data-testid="csv-account-card-linked"
      data-state={selected ? 'selected' : undefined}
      aria-pressed={flight.absorbing ? undefined : selected}
      aria-hidden={flight.absorbing || undefined}
      aria-label={flight.absorbing ? undefined : `Select ${draft.sourceValue} for merge`}
      className={cn(
        'flex min-h-[190px] flex-col justify-between',
        ACCOUNT_CARD_SURFACE,
        !painting && ACCOUNT_CARD_SURFACE_HOVER,
        flight.absorbing
          ? 'pointer-events-none z-30'
          : 'cursor-pointer',
        (selected || flight.absorbing) && ACCOUNT_CARD_SELECTED,
        (selected || flight.absorbing) && !painting && ACCOUNT_CARD_SELECTED_HOVER,
        !flight.absorbing && dimmed && 'opacity-20',
        // Keep the card hit-target for paint; mute nested hover chrome.
        painting && '[&>*]:pointer-events-none'
      )}
      onPointerDown={(event) => {
        if (
          pending ||
          mergeHolding ||
          flight.absorbing ||
          event.button !== 0 ||
          isInteractiveCardTarget(event.target)
        ) {
          return
        }
        event.preventDefault()
        onPaintStart()
      }}
      onPointerEnter={() => {
        if (pending || mergeHolding || flight.absorbing) return
        onPaintEnter()
      }}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="inline-flex h-7 items-center rounded-full bg-zinc-50 px-2.5 text-[11px] font-medium text-zinc-600">
            In your ledger
          </span>
          {mergedSourceCount > 1 ? (
            <MergeUndoButton count={mergedSourceCount} onUndo={onUndoMerge} />
          ) : null}
        </div>
        <HugeiconsIcon
          icon={CheckmarkCircle02Icon}
          size={16}
          strokeWidth={1.7}
          className="mt-1 shrink-0 text-[#504B04]"
          aria-hidden
        />
      </div>
      <div className="min-w-0">
        <p className="truncate text-[18px] font-medium tracking-[-0.02em] text-zinc-950">
          {draft.linkedEntityName}
        </p>
      </div>
      <p className="text-[11px] leading-4 text-zinc-500">
        Matched to an existing account — nothing new will be created.
      </p>
    </motion.li>
  )
}

function AccountCard({
  draft,
  index,
  pending,
  selected,
  selectionActive,
  mergeHolding,
  absorbingTarget,
  reduceMotion,
  mergedSourceCount,
  painting,
  registerCardElement,
  getCardElement,
  onChange,
  onPaintStart,
  onPaintEnter,
  onUndoMerge,
}: {
  draft: AccountDraft
  index: number
  pending: boolean
  selected: boolean
  selectionActive: boolean
  mergeHolding: boolean
  painting: boolean
  absorbingTarget: string | null
  reduceMotion: boolean
  mergedSourceCount: number
  registerCardElement: (sourceValue: string, el: HTMLElement | null) => void
  getCardElement: (sourceValue: string) => HTMLElement | undefined
  onChange: (next: AccountDraft) => void
  onPaintStart: () => void
  onPaintEnter: () => void
  onUndoMerge: () => void
}) {
  const credit = draft.kind === 'credit_card'
  const idBase = `csv-account-${index}`
  const flight = useMergeAbsorbFlight(absorbingTarget, getCardElement, reduceMotion)
  const dimmed = selectionActive && !selected
  const nameIssue = !draft.name.trim() ? 'Name this account before confirming.' : null
  const last4Issue =
    draft.cardLast4 && !/^\d{4}$/.test(draft.cardLast4)
      ? 'Card last 4 must be exactly four digits.'
      : null
  const statementIssue =
    credit && draft.statementDay && !dayInRange(draft.statementDay)
      ? 'Statement day must be between 1 and 31.'
      : null
  const dueIssue =
    credit && draft.paymentDueDay && !dayInRange(draft.paymentDueDay)
      ? 'Payment due day must be between 1 and 31.'
      : null
  const bindRef = (el: HTMLLIElement | null) => {
    flight.setNodeRef(el)
    registerCardElement(draft.sourceValue, flight.absorbing ? null : el)
  }

  return (
    <motion.li
      ref={bindRef}
      layout={reduceMotion || mergeHolding || flight.absorbing ? false : 'position'}
      initial={false}
      animate={
        flight.animate ?? {
          y: cardLiftY({
            reduceMotion,
            absorbing: flight.absorbing,
            dimmed,
            selected,
          }),
        }
      }
      transition={
        flight.animate
          ? undefined
          : {
              layout: reduceMotion ? { duration: 0 } : { ...MERGE_LAYOUT_TRANSITION },
              y: {
                duration: reduceMotion ? MERGE_SETTLE_REDUCED_MS : MERGE_SETTLE_MS,
                ease: MERGE_EASE,
              },
            }
      }
      exit={{ opacity: 0, transition: { duration: 0 } }}
      data-testid="csv-account-card"
      data-state={selected ? 'selected' : undefined}
      aria-pressed={flight.absorbing ? undefined : selected}
      aria-hidden={flight.absorbing || undefined}
      aria-label={flight.absorbing ? undefined : `Select ${draft.sourceValue} for merge`}
      className={cn(
        'flex flex-col',
        ACCOUNT_CARD_SURFACE,
        !painting && ACCOUNT_CARD_SURFACE_HOVER,
        flight.absorbing ? 'pointer-events-none z-30' : 'cursor-pointer',
        (selected || flight.absorbing) && ACCOUNT_CARD_SELECTED,
        (selected || flight.absorbing) && !painting && ACCOUNT_CARD_SELECTED_HOVER,
        !flight.absorbing && dimmed && 'opacity-20',
        painting && '[&>*]:pointer-events-none'
      )}
      onPointerDown={(event) => {
        if (
          pending ||
          mergeHolding ||
          flight.absorbing ||
          event.button !== 0 ||
          isInteractiveCardTarget(event.target)
        ) {
          return
        }
        event.preventDefault()
        onPaintStart()
      }}
      onPointerEnter={() => {
        if (pending || mergeHolding || flight.absorbing) return
        onPaintEnter()
      }}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-1.5">
          <AccountTypeSelect
            sourceValue={draft.sourceValue}
            value={draft.kind}
            pending={pending}
            onChange={(kind) => onChange({ ...draft, kind })}
          />
          {mergedSourceCount > 1 ? (
            <MergeUndoButton count={mergedSourceCount} onUndo={onUndoMerge} />
          ) : null}
        </div>
        <CardNetworkControl
          id={`${idBase}-network`}
          value={draft.cardNetwork}
          sourceValue={draft.sourceValue}
          pending={pending}
          onChange={(cardNetwork) => onChange({ ...draft, cardNetwork })}
        />
      </div>

      <div className="mt-9 flex min-w-0 items-center gap-1.5">
        <input
          id={`${idBase}-name`}
          type="text"
          value={draft.name}
          disabled={pending}
          aria-label={`Name for account ${draft.sourceValue}`}
          placeholder="Account name"
          onChange={(event) => onChange({ ...draft, name: event.target.value })}
          className={cn(
            '-mx-1.5 min-w-0 flex-1 px-1.5 py-0.5',
            'w-[calc(100%+12px)]',
            'text-[18px] font-medium tracking-[-0.02em] text-zinc-950',
            'placeholder:text-zinc-300',
            EDITABLE_SURFACE
          )}
        />
        {nameIssue ? <FieldIssueIcon message={nameIssue} /> : null}
      </div>

      <div className="mt-9 flex items-end gap-4">
        <div className="min-w-0 shrink-0">
          <CardFieldLabel>Card number</CardFieldLabel>
          <span className="mt-0.5 flex items-center gap-1.5 text-[13px] tabular-nums text-zinc-900">
            <span aria-hidden className="text-zinc-400">
              ••••
            </span>
            <input
              id={`${idBase}-last4`}
              type="text"
              inputMode="numeric"
              maxLength={4}
              value={draft.cardLast4}
              placeholder="0000"
              disabled={pending}
              aria-label={`Card last four digits for ${draft.sourceValue}`}
              onChange={(event) =>
                onChange({
                  ...draft,
                  cardLast4: event.target.value.replace(/\D/g, '').slice(0, 4),
                })
              }
              className={cn(
                'h-5 w-12 rounded-full bg-white px-2 text-center text-[11px] leading-none tabular-nums',
                'text-zinc-700 placeholder:text-zinc-400 outline-none',
                'transition-[border-color,background-color,box-shadow] duration-150',
                'disabled:opacity-50',
                'focus-visible:ring-2 focus-visible:ring-zinc-200',
                draft.cardLast4
                  ? 'border border-solid border-zinc-300 hover:border-zinc-400 focus-visible:border-zinc-400'
                  : 'border border-dashed border-zinc-300 hover:border-zinc-400 focus-visible:border-solid'
              )}
            />
            {last4Issue ? <FieldIssueIcon message={last4Issue} /> : null}
          </span>
        </div>
        {credit ? (
          <>
            <div className="min-w-0 shrink-0">
              <CardFieldLabel>Statement</CardFieldLabel>
              <span className="mt-0.5 flex items-center gap-1">
                <InlineDayInput
                  id={`${idBase}-statement-day`}
                  value={draft.statementDay}
                  placeholder="5"
                  ariaLabel={`Statement day for ${draft.sourceValue}`}
                  pending={pending}
                  onChange={(statementDay) => onChange({ ...draft, statementDay })}
                />
                {statementIssue ? <FieldIssueIcon message={statementIssue} /> : null}
              </span>
            </div>
            <div className="min-w-0 shrink-0">
              <CardFieldLabel>Due</CardFieldLabel>
              <span className="mt-0.5 flex items-center gap-1">
                <InlineDayInput
                  id={`${idBase}-payment-due-day`}
                  value={draft.paymentDueDay}
                  placeholder="25"
                  ariaLabel={`Payment due day for ${draft.sourceValue}`}
                  pending={pending}
                  onChange={(paymentDueDay) => onChange({ ...draft, paymentDueDay })}
                />
                {dueIssue ? <FieldIssueIcon message={dueIssue} /> : null}
              </span>
            </div>
          </>
        ) : null}
        <div className="ml-auto shrink-0 self-end">
          <CurrencyPicker
            id={`${idBase}-currency`}
            value={draft.currency}
            currencyCodes={CURRENCY_CODES}
            userCurrencyCodes={[draft.currency].filter(Boolean)}
            disabled={pending}
            variant="pill"
            dashed={!draft.currency}
            ariaLabel={`Native currency for ${draft.sourceValue}`}
            onValueChange={(currency) => onChange({ ...draft, currency })}
          />
        </div>
      </div>
    </motion.li>
  )
}

function AccountGroup({
  title,
  drafts,
  pending,
  draftIndex,
  selectedSourceValues,
  mergeHold,
  painting,
  reduceMotion,
  mergedSourceCount,
  registerCardElement,
  getCardElement,
  onChange,
  onPaintStart,
  onPaintEnter,
  onUndoMerge,
}: {
  title: string
  drafts: AccountDraft[]
  pending: boolean
  draftIndex: (draft: AccountDraft) => number
  selectedSourceValues: Set<string>
  mergeHold: MergeHold | null
  painting: boolean
  reduceMotion: boolean
  mergedSourceCount: (draft: AccountDraft) => number
  registerCardElement: (sourceValue: string, el: HTMLElement | null) => void
  getCardElement: (sourceValue: string) => HTMLElement | undefined
  onChange: (next: AccountDraft) => void
  onPaintStart: (sourceValue: string) => void
  onPaintEnter: (sourceValue: string) => void
  onUndoMerge: (targetSourceValue: string) => void
}) {
  if (drafts.length === 0) return null
  const selectionActive = selectedSourceValues.size > 0
  const absorbed = new Set(mergeHold?.absorbedSourceValues ?? [])
  const mergeHolding = Boolean(mergeHold)

  return (
    <section className="w-full">
      <h3 className="text-xs font-normal text-zinc-500">{title}</h3>
      {/*
        Fixed-track CSS grid (not flex-wrap): `layout="position"` can reflow
        cells without the wrap FLIP jump. Gate: occasional merge/undo only.
      */}
      <LayoutGroup id={`csv-account-group-${title}`}>
        <ul
          className="mt-3 grid grid-cols-[repeat(auto-fill,23.5rem)] gap-4 select-none"
          aria-label={title}
        >
          <AnimatePresence initial={false}>
            {drafts.map((draft) => {
              const absorbingTarget = absorbed.has(draft.sourceValue)
                ? (mergeHold?.targetSourceValue ?? null)
                : null
              return draft.linkedEntityId ? (
                <LinkedAccountCard
                  key={draft.sourceValue}
                  draft={draft}
                  pending={pending}
                  selected={selectedSourceValues.has(draft.sourceValue)}
                  selectionActive={selectionActive}
                  mergeHolding={mergeHolding}
                  painting={painting}
                  absorbingTarget={absorbingTarget}
                  reduceMotion={reduceMotion}
                  mergedSourceCount={mergedSourceCount(draft)}
                  registerCardElement={registerCardElement}
                  getCardElement={getCardElement}
                  onPaintStart={() => onPaintStart(draft.sourceValue)}
                  onPaintEnter={() => onPaintEnter(draft.sourceValue)}
                  onUndoMerge={() => onUndoMerge(draft.sourceValue)}
                />
              ) : (
                <AccountCard
                  key={draft.sourceValue}
                  draft={draft}
                  index={draftIndex(draft)}
                  pending={pending}
                  selected={selectedSourceValues.has(draft.sourceValue)}
                  selectionActive={selectionActive}
                  mergeHolding={mergeHolding}
                  painting={painting}
                  absorbingTarget={absorbingTarget}
                  reduceMotion={reduceMotion}
                  mergedSourceCount={mergedSourceCount(draft)}
                  registerCardElement={registerCardElement}
                  getCardElement={getCardElement}
                  onChange={onChange}
                  onPaintStart={() => onPaintStart(draft.sourceValue)}
                  onPaintEnter={() => onPaintEnter(draft.sourceValue)}
                  onUndoMerge={() => onUndoMerge(draft.sourceValue)}
                />
              )
            })}
          </AnimatePresence>
        </ul>
      </LayoutGroup>
    </section>
  )
}

export interface CsvImportAccountsConfirmProps {
  session: CsvImportSession
  pending: boolean
  error: string | null
  appearance?: 'workspace' | 'onboarding'
  onBack?: () => void
  onConfirm: (accounts: CsvImportAccountConfirmation[]) => void
}

export function CsvImportAccountsConfirm({
  session,
  pending,
  error,
  appearance = 'workspace',
  onBack,
  onConfirm,
}: CsvImportAccountsConfirmProps) {
  const [drafts, setDrafts] = useState<AccountDraft[]>(() => buildDrafts(session))
  const [selectedSourceValues, setSelectedSourceValues] = useState<Set<string>>(new Set())
  const [mergeHold, setMergeHold] = useState<MergeHold | null>(null)
  const [painting, setPainting] = useState(false)
  const reduceMotion = Boolean(useReducedMotion())
  const cardElementsRef = useRef(new Map<string, HTMLElement>())
  const registerCardElement = useCallback((sourceValue: string, el: HTMLElement | null) => {
    if (el) cardElementsRef.current.set(sourceValue, el)
    else cardElementsRef.current.delete(sourceValue)
  }, [])
  const getCardElement = useCallback(
    (sourceValue: string) => cardElementsRef.current.get(sourceValue),
    []
  )

  useEffect(() => {
    setDrafts(buildDrafts(session))
    setSelectedSourceValues(new Set())
    setMergeHold(null)
    // Rebuild only when the session identity changes, not on unrelated session
    // refreshes (which would wipe in-progress edits).
    // biome-ignore lint/correctness/useExhaustiveDependencies: intentional reset keys.
  }, [session.id])

  // Hold through suck-in, then drop ghost slots + clear selection in one tick
  // (avoids survivor y-lift / settle float after mergeHolding ends).
  const mergeEpochRef = useRef(0)
  useEffect(() => {
    if (!mergeHold) return
    const epoch = ++mergeEpochRef.current
    const holdMs = reduceMotion ? MERGE_HOLD_REDUCED_MS : MERGE_HOLD_MS
    const holdTimer = window.setTimeout(() => {
      if (mergeEpochRef.current !== epoch) return
      setMergeHold(null)
      setSelectedSourceValues(new Set())
    }, holdMs)
    return () => {
      window.clearTimeout(holdTimer)
    }
  }, [mergeHold, reduceMotion])

  const canConfirm = drafts.every((draft) => draftIssue(canonicalDraftFor(draft, drafts)) === null)
  const absorbedHold = new Set(mergeHold?.absorbedSourceValues ?? [])
  const survivorDrafts = drafts.filter(
    (draft) => !draft.mergeTargetSourceValue || draft.mergeTargetSourceValue === draft.sourceValue
  )
  // During hold, keep absorbed drafts in the list as invisible placeholders.
  const displayDrafts = drafts.filter(
    (draft) =>
      !draft.mergeTargetSourceValue ||
      draft.mergeTargetSourceValue === draft.sourceValue ||
      absorbedHold.has(draft.sourceValue)
  )
  const assetDrafts = displayDrafts.filter((draft) => draft.kind === 'asset')
  const liabilityDrafts = displayDrafts.filter((draft) => draft.kind === 'liability')
  const creditDrafts = displayDrafts.filter((draft) => draft.kind === 'credit_card')
  const selectedDrafts = survivorDrafts.filter((draft) =>
    selectedSourceValues.has(draft.sourceValue)
  )
  const draftIndex = (draft: AccountDraft) =>
    drafts.findIndex((item) => item.sourceValue === draft.sourceValue)
  const handleDraftChange = (next: AccountDraft) =>
    setDrafts((current) =>
      current.map((item) => (item.sourceValue === next.sourceValue ? next : item))
    )

  /**
   * Click-drag paint select across account cards (Finder-style):
   * pointerdown toggles the first card and locks add/remove mode; pointerenter
   * while held paints that mode onto each new card. Asset + Credit share one session.
   */
  const paintSelectRef = useRef<{
    active: boolean
    mode: 'add' | 'remove'
    visited: Set<string>
  } | null>(null)

  useEffect(() => {
    const endPaint = () => {
      if (!paintSelectRef.current?.active) return
      paintSelectRef.current = null
      setPainting(false)
    }
    window.addEventListener('pointerup', endPaint)
    window.addEventListener('pointercancel', endPaint)
    return () => {
      window.removeEventListener('pointerup', endPaint)
      window.removeEventListener('pointercancel', endPaint)
    }
  }, [])

  // Click empty space (outside cards / merge toolbar / menus) to clear selection.
  useEffect(() => {
    if (selectedSourceValues.size === 0 || mergeHold || painting) return
    const onPointerDown = (event: PointerEvent) => {
      if (event.button !== 0 || paintSelectRef.current?.active) return
      const target = event.target
      if (!(target instanceof Element)) return
      if (
        target.closest(
          '[data-testid="csv-account-card"], [data-testid="csv-account-card-linked"], [data-csv-account-selection-toolbar], [data-radix-popper-content-wrapper]'
        )
      ) {
        return
      }
      setSelectedSourceValues(new Set())
    }
    document.addEventListener('pointerdown', onPointerDown)
    return () => document.removeEventListener('pointerdown', onPointerDown)
  }, [selectedSourceValues.size, mergeHold, painting])

  const handlePaintStart = (sourceValue: string) => {
    if (mergeHold || pending) return
    const adding = !selectedSourceValues.has(sourceValue)
    paintSelectRef.current = {
      active: true,
      mode: adding ? 'add' : 'remove',
      visited: new Set([sourceValue]),
    }
    setPainting(true)
    setSelectedSourceValues((current) => {
      const next = new Set(current)
      if (adding) next.add(sourceValue)
      else next.delete(sourceValue)
      return next
    })
  }

  const handlePaintEnter = (sourceValue: string) => {
    const session = paintSelectRef.current
    if (!session?.active || mergeHold || pending || session.visited.has(sourceValue)) return
    session.visited.add(sourceValue)
    setSelectedSourceValues((current) => {
      const next = new Set(current)
      if (session.mode === 'add') next.add(sourceValue)
      else next.delete(sourceValue)
      return next
    })
  }

  const mergedSourceCount = (draft: AccountDraft) =>
    drafts.filter((candidate) => candidate.mergeTargetSourceValue === draft.sourceValue).length || 1

  const handleMerge = (targetSourceValue: string) => {
    if (mergeHold) return
    // Expand selection to the full merge group so already-linked sources stay
    // on the same merge_key — but do NOT re-animate those hidden members.
    const sourceValuesToMerge = new Set(
      drafts
        .filter(
          (draft) =>
            selectedSourceValues.has(draft.sourceValue) ||
            Boolean(
              draft.mergeTargetSourceValue &&
                selectedSourceValues.has(draft.mergeTargetSourceValue)
            )
        )
        .map((draft) => draft.sourceValue)
    )
    const targetIndex = drafts.findIndex((draft) => draft.sourceValue === targetSourceValue)
    if (sourceValuesToMerge.size < 2 || targetIndex < 0) return
    // Only currently-visible survivor cards suck in this round.
    const absorbedSourceValues = [...sourceValuesToMerge].filter((value) => {
      if (value === targetSourceValue) return false
      const draft = drafts.find((item) => item.sourceValue === value)
      if (!draft) return false
      return (
        !draft.mergeTargetSourceValue || draft.mergeTargetSourceValue === draft.sourceValue
      )
    })
    const mergeKey = `csv-account-merge-${targetIndex}`
    setDrafts((current) =>
      current.map((draft) =>
        sourceValuesToMerge.has(draft.sourceValue)
          ? { ...draft, mergeKey, mergeTargetSourceValue: targetSourceValue }
          : draft
      )
    )
    // Keep survivor + newly absorbed selected through the hold so lift/shadow
    // stay up until slot collapse (toolbar is hidden while mergeHold is set).
    setSelectedSourceValues(new Set([targetSourceValue, ...absorbedSourceValues]))
    setMergeHold({ targetSourceValue, absorbedSourceValues })
  }

  const handleUndoMerge = (targetSourceValue: string) => {
    mergeEpochRef.current += 1
    setMergeHold(null)
    setDrafts((current) =>
      current.map((draft) =>
        draft.mergeTargetSourceValue === targetSourceValue
          ? { ...draft, mergeKey: null, mergeTargetSourceValue: null }
          : draft
      )
    )
    setSelectedSourceValues(new Set())
  }

  const confirmAccounts = () =>
    onConfirm(
      drafts.map((draft) => confirmationFromDraft(draft, canonicalDraftFor(draft, drafts)))
    )

  const onboarding = appearance === 'onboarding'

  return (
    <div
      className={cn(
        'relative flex min-h-0 flex-1 flex-col',
        onboarding && 'w-full overflow-visible'
      )}
      data-testid="csv-accounts-confirm"
    >
      <div
        className={cn(
          'min-h-0 flex-1',
          onboarding ? 'overflow-visible' : 'overflow-y-auto px-6 py-8 pb-24 lg:px-8'
        )}
      >
        {/*
          Four fixed-width cards (23.5rem) + three gaps (1rem) = 97rem.
          Cards keep the original max-w-3xl / 2-col width; only the page widens.
        */}
        <div className={cn('mx-auto w-full', onboarding ? 'max-w-3xl' : 'max-w-[97rem]')}>
          {!onboarding ? (
            <p className="text-[11px] font-normal text-zinc-500">Step 1 of 2 · Accounts</p>
          ) : null}
          <h2 className="mt-1 text-balance text-xl font-medium tracking-[-0.03em] text-zinc-950">
            Confirm the accounts in this file
          </h2>
          <p className="mt-2 max-w-2xl text-pretty text-xs leading-5 text-zinc-500">
            We found {drafts.length === 1 ? 'one account' : `${drafts.length} accounts`}. Merge any
            duplicates before continuing.
          </p>

          {drafts.length === 0 ? (
            <p
              className={cn(
                'mt-6 rounded-xl bg-zinc-50/60 px-4 py-3 text-pretty text-xs leading-5 text-zinc-600',
                'shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_-1px_rgba(0,0,0,0.06)]'
              )}
            >
              No accounts were detected in this file. Transactions will use the account you pick
              during review.
            </p>
          ) : (
            <div className="mt-8 flex flex-col gap-8">
              <AccountGroup
                title="Asset"
                drafts={assetDrafts}
                pending={pending}
                draftIndex={draftIndex}
                selectedSourceValues={selectedSourceValues}
                mergeHold={mergeHold}
                painting={painting}
                reduceMotion={reduceMotion}
                mergedSourceCount={mergedSourceCount}
                registerCardElement={registerCardElement}
                getCardElement={getCardElement}
                onChange={handleDraftChange}
                onPaintStart={handlePaintStart}
                onPaintEnter={handlePaintEnter}
                onUndoMerge={handleUndoMerge}
              />
              <AccountGroup
                title="Liability"
                drafts={liabilityDrafts}
                pending={pending}
                draftIndex={draftIndex}
                selectedSourceValues={selectedSourceValues}
                mergeHold={mergeHold}
                painting={painting}
                reduceMotion={reduceMotion}
                mergedSourceCount={mergedSourceCount}
                registerCardElement={registerCardElement}
                getCardElement={getCardElement}
                onChange={handleDraftChange}
                onPaintStart={handlePaintStart}
                onPaintEnter={handlePaintEnter}
                onUndoMerge={handleUndoMerge}
              />
              <AccountGroup
                title="Credit card"
                drafts={creditDrafts}
                pending={pending}
                draftIndex={draftIndex}
                selectedSourceValues={selectedSourceValues}
                mergeHold={mergeHold}
                painting={painting}
                reduceMotion={reduceMotion}
                mergedSourceCount={mergedSourceCount}
                registerCardElement={registerCardElement}
                getCardElement={getCardElement}
                onChange={handleDraftChange}
                onPaintStart={handlePaintStart}
                onPaintEnter={handlePaintEnter}
                onUndoMerge={handleUndoMerge}
              />
            </div>
          )}

          {error ? (
            <p role="alert" className="mt-4 text-xs text-red-600">
              {error}
            </p>
          ) : null}
        </div>
      </div>
      {!mergeHold ? (
        <div
          className={cn(
            onboarding
              ? 'pointer-events-none fixed inset-x-0 bottom-6 z-40 px-6'
              : 'pointer-events-none absolute inset-x-0 bottom-6 z-40 px-6 lg:px-8'
          )}
        >
          <div
            className={cn(
              'pointer-events-auto mx-auto flex w-full justify-center',
              onboarding ? 'max-w-3xl' : 'max-w-[97rem]'
            )}
          >
            <CsvImportAccountsMergeBulkBar
              disabled={pending}
              selectedAccounts={selectedDrafts.map((draft) => ({
                id: draft.sourceValue,
                name: draft.name,
                card_network: draft.cardNetwork,
                card_last4: draft.cardLast4 || null,
              }))}
              onMerge={handleMerge}
              onClear={() => setSelectedSourceValues(new Set())}
            />
          </div>
        </div>
      ) : null}
      {onboarding ? (
        <div className="mt-6 flex items-center justify-between">
          {onBack ? (
            <Button type="button" variant="ghost" className="-ml-2" onClick={onBack}>
              <HugeiconsIcon icon={ArrowLeft01Icon} size={15} strokeWidth={1.7} aria-hidden />
              Back
            </Button>
          ) : (
            <span />
          )}
          <Button type="button" disabled={pending || !canConfirm} onClick={confirmAccounts}>
            {pending ? 'Confirming…' : 'Continue'}
          </Button>
        </div>
      ) : (
        <CsvImportConfirmPill
          countIcon={CheckmarkCircle01Icon}
          countLabel={csvImportCountLabel(survivorDrafts.length, 'account', 'accounts')}
          actionLabel={pending ? 'Confirming…' : 'Confirm accounts'}
          disabled={pending || !canConfirm}
          onAction={confirmAccounts}
        />
      )}
    </div>
  )
}
