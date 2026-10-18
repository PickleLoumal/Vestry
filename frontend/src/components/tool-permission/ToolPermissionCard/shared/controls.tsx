import { CategoryIconPreview } from '@/features/categories/categoryIcons'
import type { ReactNode } from 'react'
import type {
  TransactionAccounts,
  CategoryOption,
  TransactionType,
} from '@/components/transactions/types'
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select'
import { cn } from '@/lib/utils'
import currencyCodes from '@/shared/currency-codes.json'
import { humanizeKey } from './formatters'
import type { DraftValue, ProposalFieldConfig } from './types'

export type ProposalLedgerDraftCtx = {
  timezone?: string
  transactionType: TransactionType
  accountsData: TransactionAccounts | undefined
  categoryOptions: CategoryOption[]
  tagOptions: string[]
}

export const renderDraftInput = (
  field: ProposalFieldConfig,
  value: DraftValue,
  onChange: (next: DraftValue) => void,
  disabled: boolean,
  id?: string
) => {
  if (field.kind === 'boolean') {
    return (
      <label className="inline-flex items-center gap-2 text-sm text-foreground">
        <input
          id={id}
          type="checkbox"
          className="h-4 w-4 rounded border-border-strong"
          checked={Boolean(value)}
          onChange={(event) => onChange(event.target.checked)}
          disabled={disabled}
        />
        {value === true ? 'Enabled' : 'Disabled'}
      </label>
    )
  }

  if (field.kind === 'select') {
    return (
      <ProposalDraftSelect
        id={id}
        value={String(value)}
        onChange={(v) => onChange(v)}
        disabled={disabled}
        allowEmpty
        options={(field.options ?? []).map((option) => ({ value: option, label: option }))}
      />
    )
  }

  if (field.kind === 'json') {
    return (
      <textarea
        id={id}
        className="min-h-24 w-full resize-y rounded-md border border-border-strong bg-background px-3 py-2 font-mono text-xs text-foreground"
        value={String(value)}
        onChange={(event) => onChange(event.target.value)}
        disabled={disabled}
      />
    )
  }

  return (
    <input
      id={id}
      type={field.kind === 'date' ? 'date' : 'text'}
      inputMode={field.kind === 'number' ? 'decimal' : undefined}
      className={cn(
        'w-full rounded-md border border-border-strong bg-background px-3 py-2 text-sm text-foreground',
        field.kind === 'number' && 'tabular-nums'
      )}
      value={String(value)}
      onChange={(event) => onChange(event.target.value)}
      disabled={disabled}
      placeholder={field.kind === 'tags' ? 'comma,separated,tags' : undefined}
    />
  )
}

const draftControlClass =
  'w-full rounded-md border border-input bg-background px-3 py-2 text-sm text-foreground'

const PROPOSAL_SELECT_EMPTY = '__vestry_proposal_select_none__'

type ProposalDraftSelectOption = { value: string; label: string; icon?: ReactNode }

export function ProposalDraftSelect(props: {
  id?: string
  value: string
  onChange: (next: string) => void
  disabled?: boolean
  allowEmpty?: boolean
  placeholder?: string
  emptyLabel?: string
  options: readonly ProposalDraftSelectOption[]
}) {
  const {
    value,
    onChange,
    disabled,
    allowEmpty = true,
    placeholder = '—',
    emptyLabel = '—',
    options,
  } = props
  const trimmed = String(value ?? '').trim()
  const orphan =
    trimmed !== '' && !options.some((o) => o.value === trimmed)
      ? [{ value: trimmed, label: 'Current value' as const }]
      : []
  const merged: ProposalDraftSelectOption[] = [...options, ...orphan]

  const selectedValue =
    trimmed === ''
      ? allowEmpty
        ? PROPOSAL_SELECT_EMPTY
        : (merged[0]?.value ?? PROPOSAL_SELECT_EMPTY)
      : trimmed

  return (
    <Select
      value={selectedValue}
      onValueChange={(v) => onChange(v === PROPOSAL_SELECT_EMPTY ? '' : v)}
      disabled={disabled}
    >
      <SelectTrigger id={props.id} className="w-full">
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent position="popper">
        <SelectGroup>
          {allowEmpty ? <SelectItem value={PROPOSAL_SELECT_EMPTY}>{emptyLabel}</SelectItem> : null}
          {merged.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              <span className="inline-flex items-center gap-2">{o.icon}{o.label}</span>
            </SelectItem>
          ))}
        </SelectGroup>
      </SelectContent>
    </Select>
  )
}

export function renderCreateTransactionDraftControl(
  field: ProposalFieldConfig,
  value: DraftValue,
  onChange: (next: DraftValue) => void,
  disabled: boolean,
  ledger: ProposalLedgerDraftCtx
) {
  if (field.kind === 'select' && field.key === 'type') {
    const opts = (field.options ?? []).map((opt) => ({ value: opt, label: opt }))
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={(v) => onChange(v)}
        disabled={disabled}
        allowEmpty
        options={opts}
      />
    )
  }

  if (field.key === 'source_account_id') {
    const opts = ledger.accountsData?.source_accounts ?? []
    const v = String(value ?? '')
    return (
      <ProposalDraftSelect
        value={v}
        onChange={onChange}
        disabled={disabled}
        options={opts.map((a) => ({
          value: a.id,
          label: `${a.name} (${a.currency_code})`,
        }))}
      />
    )
  }

  if (field.key === 'destination_account_id') {
    if (ledger.transactionType !== 'transfer') {
      return (
        <input
          type="text"
          className={draftControlClass}
          value=""
          disabled
          readOnly
          aria-label="Not used for this transaction type"
        />
      )
    }
    const opts = ledger.accountsData?.destination_accounts ?? []
    const v = String(value ?? '')
    return (
      <ProposalDraftSelect
        value={v}
        onChange={onChange}
        disabled={disabled}
        options={opts.map((a) => ({
          value: a.id,
          label: `${a.name} (${a.currency_code})`,
        }))}
      />
    )
  }

  if (field.key === 'category_id') {
    const opts = ledger.categoryOptions
    const v = String(value ?? '')
    return (
      <ProposalDraftSelect
        value={v}
        onChange={onChange}
        disabled={disabled}
        options={opts.map((c) => ({
          value: c.id,
          label: c.full_path ?? c.name,
          icon: <CategoryIconPreview iconKey={c.icon_key} name={c.name} size={20} />,
        }))}
      />
    )
  }

  if (field.key === 'tags') {
    const opts = ledger.tagOptions
    const raw = String(value ?? '').trim()
    const primary =
      raw
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)[0] ?? ''
    return (
      <ProposalDraftSelect
        value={primary}
        onChange={onChange}
        disabled={disabled}
        placeholder="Select tag"
        emptyLabel="Select tag"
        options={opts.map((t) => ({ value: t, label: t }))}
      />
    )
  }

  return renderDraftInput(field, value, onChange, disabled)
}

export function renderInstallmentDraftControl(
  field: ProposalFieldConfig,
  value: DraftValue,
  onChange: (next: DraftValue) => void,
  disabled: boolean,
  ledger: ProposalLedgerDraftCtx
) {
  if (field.kind === 'select') {
    const opts = (field.options ?? []).map((opt) => ({
      value: opt,
      label: field.key === 'frequency' ? humanizeKey(opt) : opt,
    }))
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={(v) => onChange(v)}
        disabled={disabled}
        options={opts}
      />
    )
  }

  if (field.key === 'account_id') {
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={onChange}
        disabled={disabled}
        options={(ledger.accountsData?.source_accounts ?? []).map((a) => ({
          value: a.id,
          label: `${a.name} (${a.currency_code})`,
        }))}
      />
    )
  }

  if (field.key === 'category_id') {
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={onChange}
        disabled={disabled}
        options={ledger.categoryOptions.map((c) => ({
          value: c.id,
          label: c.full_path ?? c.name,
          icon: <CategoryIconPreview iconKey={c.icon_key} name={c.name} size={20} />,
        }))}
      />
    )
  }

  if (field.key === 'tags') {
    const raw = String(value ?? '').trim()
    const primary =
      raw
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)[0] ?? ''
    return (
      <ProposalDraftSelect
        value={primary}
        onChange={onChange}
        disabled={disabled}
        placeholder="Select tag"
        emptyLabel="Select tag"
        options={ledger.tagOptions.map((t) => ({ value: t, label: t }))}
      />
    )
  }

  return renderDraftInput(field, value, onChange, disabled)
}

export function renderSubscriptionDraftControl(
  field: ProposalFieldConfig,
  value: DraftValue,
  onChange: (next: DraftValue) => void,
  disabled: boolean,
  ledger: ProposalLedgerDraftCtx
) {
  if (field.key === 'currency') {
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={onChange}
        disabled={disabled}
        options={currencyCodes.map((currency) => ({
          value: currency,
          label: currency,
        }))}
      />
    )
  }

  if (field.key === 'account_id') {
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={onChange}
        disabled={disabled}
        options={(ledger.accountsData?.source_accounts ?? []).map((a) => ({
          value: a.id,
          label: `${a.name} (${a.currency_code})`,
        }))}
      />
    )
  }

  if (field.key === 'category_id') {
    return (
      <ProposalDraftSelect
        value={String(value ?? '')}
        onChange={onChange}
        disabled={disabled}
        options={ledger.categoryOptions.map((c) => ({
          value: c.id,
          label: c.full_path ?? c.name,
          icon: <CategoryIconPreview iconKey={c.icon_key} name={c.name} size={20} />,
        }))}
      />
    )
  }

  if (field.key === 'tags') {
    const raw = String(value ?? '').trim()
    const primary =
      raw
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)[0] ?? ''
    return (
      <ProposalDraftSelect
        value={primary}
        onChange={onChange}
        disabled={disabled}
        placeholder="Select tag"
        emptyLabel="Select tag"
        options={ledger.tagOptions.map((t) => ({ value: t, label: t }))}
      />
    )
  }

  return renderDraftInput(field, value, onChange, disabled)
}
