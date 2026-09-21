import type { ProposalCardProps } from '@/components/tool-permission/ToolPermissionCard/types'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { useAccountsForType } from '@/components/transactions/api'
import type { CategoryOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { VestryCard } from '@/components/ui/VestryCard'
import { useListCategoriesCategoriesGet } from '@/shared/api'
import { customFetch } from '@/shared/api/fetcher'
import type { IWorkbookData } from '@univerjs/presets'
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import LedgerWorkbook, { type LedgerWorkbookHandle } from './LedgerWorkbook'
import { type Lookup, proposalSheets, proposalWorkbook, workbookPatches } from './model'
import { registerLedgerEditor } from './pendingEdits'

export type SavedWorkbook = { snapshot: IWorkbookData; version: number }
type Props = ProposalCardProps & {
  onClose: (workbook?: SavedWorkbook) => void
  savedWorkbook?: SavedWorkbook
  confirmation: ReactNode
}

function uniqueLabels(options: { id: string; label: string }[]) {
  const unique = [...new Map(options.map((option) => [option.id, option])).values()]
  const counts = new Map<string, number>()
  for (const option of unique) counts.set(option.label, (counts.get(option.label) ?? 0) + 1)
  return unique.map((option) => ({
    ...option,
    label: counts.get(option.label) === 1 ? option.label : `${option.label} [${option.id}]`,
  }))
}

export default function ProposalSpreadsheet(props: Props) {
  const accounts = useAccountsForType('transfer')
  const categories = useListCategoriesCategoriesGet()
  const lookup = useMemo<Lookup>(() => {
    const accountOptions = [
      ...(accounts.data?.source_accounts ?? []),
      ...(accounts.data?.destination_accounts ?? []),
    ]
    const accountLabels = uniqueLabels(
      accountOptions.map((account) => ({
        id: account.id,
        label: `${account.name} · ${account.currency_code}`,
      }))
    )
    const categoryItems = (categories.data as { items?: CategoryOption[] } | undefined)?.items ?? []
    return {
      account_id: accountLabels,
      source_account_id: accountLabels,
      destination_account_id: accountLabels,
      category_id: uniqueLabels(
        categoryItems
          .filter((category) => category.is_leaf !== false)
          .map((category) => ({
            id: category.id,
            label: category.full_path || category.name,
          }))
      ),
    }
  }, [accounts.data, categories.data])
  const ready = !accounts.isPending && !categories.isPending
  return createPortal(
    <aside
      aria-label="Ledger draft spreadsheet"
      className="fixed inset-y-3 right-3 z-40 w-[min(1120px,85vw)]"
    >
      <VestryCard className="flex h-full flex-col">
        <WorkbookPanel
          {...props}
          lookup={lookup}
          ready={ready}
          lookupError={accounts.isError || categories.isError}
        />
      </VestryCard>
    </aside>,
    document.body
  )
}

function WorkbookPanel({
  lookup,
  ready,
  lookupError,
  confirmation,
  onClose,
  ...props
}: Props & { lookup: Lookup; ready: boolean; lookupError: boolean }) {
  const propsRef = useRef(props)
  propsRef.current = props
  const [initialGroup] = useState(() => structuredClone(props.proposalGroup))
  const sheets = useMemo(() => proposalSheets(initialGroup), [initialGroup])
  const baseline = useRef(sheets)
  const latestSnapshot = useRef<IWorkbookData | null>(null)
  const savedVersion = useRef(props.proposalGroup.version)
  const handle = useRef<LedgerWorkbookHandle | null>(null)
  const inFlight = useRef<Promise<number> | null>(null)
  const autosave = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [dirty, setDirty] = useState(false)
  const editable =
    props.canAct && props.proposalGroup.status === 'pending' && !!props.onEditProposalGroupItem

  const flush = useCallback(async (): Promise<number> => {
    if (inFlight.current) return inFlight.current
    if (!handle.current) throw new Error('Wait for the spreadsheet to load.')
    const run = async () => {
      setSaving(true)
      setError('')
      try {
        const snapshot = await handle.current!.read()
        latestSnapshot.current = snapshot
        const changes = workbookPatches(snapshot, baseline.current, lookup)
        if (!changes.length) {
          setDirty(false)
          return Math.max(savedVersion.current, propsRef.current.proposalGroup.version)
        }
        if (!propsRef.current.onEditProposalGroupItem || !propsRef.current.canAct)
          throw new Error('This proposal is read-only.')
        const endpoint = `/agents/proposal-groups/${encodeURIComponent(initialGroup.group_id)}`
        let current = (await customFetch<{ proposal_group: ProposalGroupView }>(endpoint))
          .proposal_group
        for (const change of changes) {
          const before = baseline.current
            .flatMap((sheet) => sheet.items)
            .find((item) => item.item_id === change.itemId)!
          const remote = current.items.find((item) => item.item_id === change.itemId)
          if (!remote || remote.status !== 'pending')
            throw new Error('A proposal changed status. Reopen the table to review it.')
          for (const key of Object.keys(change.patch)) {
            if (
              JSON.stringify(remote.current_revision.payload[key]) !==
              JSON.stringify(before.current_revision.payload[key])
            ) {
              throw new Error(
                `“${key}” changed in Chat while you were editing. Reopen the table to review the latest value.`
              )
            }
          }
          const savedGroup = await propsRef.current.onEditProposalGroupItem(
            propsRef.current.messageId,
            initialGroup.group_id,
            change.itemId,
            current.version,
            change.patch
          )
          if (!savedGroup)
            throw new Error('The edit did not return a saved proposal. Please retry.')
          current = savedGroup
          const saved = current.items.find((item) => item.item_id === change.itemId)
          if (
            !saved ||
            saved.current_revision.revision_id === remote.current_revision.revision_id
          ) {
            throw new Error('The edit was not saved. Your table is still open; please retry.')
          }
          // Update only acknowledged rows; successful edits survive a later row failure.
          before.current_revision = saved.current_revision
          savedVersion.current = current.version
        }
        setDirty(false)
        return current.version
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : 'Could not save the table.')
        throw reason
      } finally {
        setSaving(false)
      }
    }
    inFlight.current = run().finally(() => {
      inFlight.current = null
    })
    return inFlight.current
  }, [initialGroup.group_id, lookup])

  useEffect(
    () => registerLedgerEditor(initialGroup.group_id, flush),
    [initialGroup.group_id, flush]
  )
  useEffect(
    () => () => {
      if (autosave.current) clearTimeout(autosave.current)
    },
    []
  )

  const close = async () => {
    if (!handle.current) {
      onClose()
      return
    }
    try {
      const version = await flush()
      onClose(latestSnapshot.current ? { snapshot: latestSnapshot.current, version } : undefined)
    } catch {
      /* Keep the edited workbook visible on failure. */
    }
  }

  return (
    <>
      <header className="flex items-center justify-between gap-4 px-4 py-3">
        <div>
          <h2 className="text-sm font-medium">{props.proposalGroup.title || 'Ledger draft'}</h2>
          <output className="block text-xs text-muted-foreground">
            {saving
              ? 'Saving draft…'
              : dirty
                ? 'Unsaved changes'
                : `${initialGroup.items.length} proposals`}
          </output>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => void close()}
          disabled={saving}
        >
          Close
        </Button>
      </header>
      {error && (
        <div className="px-4 py-2 text-sm">
          <p role="alert" className="text-destructive">
            {error}
          </p>
          <Button
            type="button"
            variant="link"
            size="sm"
            className="mt-1 px-0"
            onClick={() => onClose()}
            disabled={saving}
          >
            Discard unsaved table edits and close
          </Button>
        </div>
      )}
      <div className="min-h-0 flex-1">
        {lookupError ? (
          <p role="alert" className="p-4 text-sm">
            Could not load account or category choices. Close and reopen to retry.
          </p>
        ) : ready ? (
          <LedgerWorkbook
            initialData={
              props.savedWorkbook?.version === initialGroup.version
                ? props.savedWorkbook.snapshot
                : proposalWorkbook(initialGroup, sheets, lookup)
            }
            sheets={sheets}
            lookup={lookup}
            editable={editable && !saving}
            onReady={(value) => {
              handle.current = value
            }}
            onChange={() => {
              setDirty(true)
              if (autosave.current) clearTimeout(autosave.current)
              autosave.current = setTimeout(() => {
                void flush().catch(() => {})
              }, 1000)
            }}
          />
        ) : (
          <output className="block p-4 text-sm text-muted-foreground">Loading spreadsheet…</output>
        )}
      </div>
      <footer className="flex justify-end border-t border-border px-4 py-3">{confirmation}</footer>
    </>
  )
}
