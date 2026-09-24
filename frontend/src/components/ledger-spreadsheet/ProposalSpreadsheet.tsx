import type { ProposalCardProps } from '@/components/tool-permission/ToolPermissionCard/types'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { useAccountsForType } from '@/components/transactions/api'
import type { CategoryOption } from '@/components/transactions/types'
import { Button } from '@/components/ui/Button'
import { useListCategoriesCategoriesGet } from '@/shared/api'
import { customFetch } from '@/shared/api/fetcher'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import LedgerWorkbook, { type LedgerWorkbookHandle } from './LedgerWorkbook'
import {
  type Lookup,
  proposalRowValues,
  proposalSheets,
  proposalWorkbook,
  workbookPatches,
} from './model'
import { registerLedgerEditor } from './pendingEdits'

type Props = ProposalCardProps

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
        categoryItems.map((category) => ({
          id: category.id,
          label: category.full_path || category.name,
        }))
      ),
    }
  }, [accounts.data, categories.data])
  const lookupError = accounts.isError || categories.isError
  useEffect(() => {
    if (!lookupError) {
      toast.dismiss(`proposal-lookup:${props.proposalGroup.group_id}`)
      return
    }
    toast.error('Could not load account or category choices.', {
      id: `proposal-lookup:${props.proposalGroup.group_id}`,
      duration: Number.POSITIVE_INFINITY,
      action: (
        <Button
          size="xs"
          className="ml-auto"
          onClick={() => {
            void accounts.refetch()
            void categories.refetch()
          }}
        >
          Retry
        </Button>
      ),
    })
  }, [lookupError, accounts.refetch, categories.refetch, props.proposalGroup.group_id])
  const ready = !accounts.isPending && !categories.isPending
  return <WorkbookPanel {...props} lookup={lookup} ready={ready} lookupError={lookupError} />
}

function WorkbookPanel({
  lookup,
  ready,
  lookupError,
  ...props
}: Props & { lookup: Lookup; ready: boolean; lookupError: boolean }) {
  const propsRef = useRef(props)
  propsRef.current = props
  const [initialGroup, setInitialGroup] = useState(() => structuredClone(props.proposalGroup))
  const sheets = useMemo(() => proposalSheets(initialGroup), [initialGroup])
  const baseline = useRef(sheets)
  const savedVersion = useRef(props.proposalGroup.version)
  const handle = useRef<LedgerWorkbookHandle | null>(null)
  const inFlight = useRef<Promise<number> | null>(null)
  const autosave = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [saving, setSaving] = useState(false)
  const dirty = useRef(false)
  const [resetCount, setResetCount] = useState(0)
  const editable =
    props.canAct && props.proposalGroup.status === 'pending' && !!props.onEditProposalGroupItem

  const reset = useCallback(() => {
    if (autosave.current) clearTimeout(autosave.current)
    const group = structuredClone(propsRef.current.proposalGroup)
    baseline.current = proposalSheets(group)
    savedVersion.current = group.version
    setInitialGroup(group)
    setResetCount((value) => value + 1)
    dirty.current = false
    toast.dismiss(`proposal-save:${initialGroup.group_id}`)
  }, [initialGroup.group_id])

  const flush = useCallback(async (): Promise<number> => {
    if (inFlight.current) return inFlight.current
    // No workbook means there cannot be local edits to save.
    const currentProps = propsRef.current
    const readOnly =
      !currentProps.canAct ||
      currentProps.proposalGroup.status !== 'pending' ||
      !currentProps.onEditProposalGroupItem
    if (!handle.current || (readOnly && !dirty.current))
      return Math.max(savedVersion.current, currentProps.proposalGroup.version)
    const run = async () => {
      setSaving(true)
      try {
        const snapshot = await handle.current!.read()
        const changes = workbookPatches(snapshot, baseline.current, lookup)
        if (!changes.length) {
          dirty.current = false
          toast.dismiss(`proposal-save:${initialGroup.group_id}`)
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
          const fieldPatch =
            before.action_type === 'revise_transaction'
              ? (change.patch.patch as Record<string, unknown>)
              : change.patch
          for (const key of Object.keys(fieldPatch)) {
            if (
              JSON.stringify(proposalRowValues(remote)[key]) !==
              JSON.stringify(proposalRowValues(before)[key])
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
        dirty.current = false
        toast.dismiss(`proposal-save:${initialGroup.group_id}`)
        return current.version
      } catch (reason) {
        toast.error(reason instanceof Error ? reason.message : 'Could not save the table.', {
          id: `proposal-save:${initialGroup.group_id}`,
          duration: Number.POSITIVE_INFINITY,
          action: (
            <Button
              size="xs"
              onClick={() => {
                void flush().catch(() => {})
              }}
            >
              Retry
            </Button>
          ),
          cancel: (
            <Button size="xs" variant="outline" className="ml-auto rounded-full" onClick={reset}>
              Discard
            </Button>
          ),
        })
        throw reason
      } finally {
        setSaving(false)
      }
    }
    inFlight.current = run().finally(() => {
      inFlight.current = null
    })
    return inFlight.current
  }, [initialGroup.group_id, lookup, reset])

  useEffect(
    () => registerLedgerEditor(initialGroup.group_id, flush),
    [initialGroup.group_id, flush]
  )
  useEffect(
    () => () => {
      if (autosave.current) clearTimeout(autosave.current)
      toast.dismiss(`proposal-save:${initialGroup.group_id}`)
      toast.dismiss(`proposal-lookup:${initialGroup.group_id}`)
    },
    [initialGroup.group_id]
  )

  useEffect(() => {
    if (dirty.current || saving || props.proposalGroup.version <= savedVersion.current) return
    const group = structuredClone(props.proposalGroup)
    baseline.current = proposalSheets(group)
    savedVersion.current = group.version
    setInitialGroup(group)
  }, [props.proposalGroup, saving])

  return (
    <div className="min-h-0 flex-1">
      {ready && !lookupError && (
        <LedgerWorkbook
          key={`${initialGroup.version}:${resetCount}`}
          initialData={proposalWorkbook(initialGroup, sheets, lookup)}
          sheets={sheets}
          lookup={lookup}
          editable={editable && !saving}
          onReady={(value) => {
            handle.current = value
          }}
          onChange={() => {
            // The debounce must see this edit immediately, before React renders again.
            dirty.current = true
            if (autosave.current) clearTimeout(autosave.current)
            autosave.current = setTimeout(() => {
              void flush().catch(() => {})
            }, 1000)
          }}
        />
      )}
    </div>
  )
}
