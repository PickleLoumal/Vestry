import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { useTransactionAccounts } from '@/components/transactions/api'
import {
  BUSINESS_TAG_FALLBACK,
  resolveBusinessTagOptions,
  useTransactionBusinessTags,
} from '@/components/transactions/useTransactionBusinessTags'
import { Button } from '@/components/ui/Button'
import { RunningSpinner } from '@/components/ui/spinner'
import type { CategoryRecord } from '@/features/categories/types'
import type { ProposalSource } from '@/pages/ChatPage/chatWorkspaceFiles'
import { useListCategoriesCategoriesGet } from '@/shared/api'
import { customFetch } from '@/shared/api/fetcher'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import LedgerWorkbook, { type LedgerWorkbookHandle } from './LedgerWorkbook'
import { WorkbookPickerOptionsContext, workbookPickerOptions } from './WorkbookCellPicker'
import {
  type Lookup,
  proposalRowValues,
  proposalSheets,
  proposalWorkbook,
  workbookPatches,
} from './model'
import { registerLedgerEditor } from './pendingEdits'

type Props = ProposalSource & { active?: boolean }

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
  const accounts = useTransactionAccounts()
  const tags = useTransactionBusinessTags()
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
    const categoryItems = (categories.data as { items?: CategoryRecord[] } | undefined)?.items ?? []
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
  const pickerOptions = useMemo(
    () =>
      workbookPickerOptions(
        { transfer: accounts.data, expense: accounts.data, income: accounts.data },
        (categories.data?.items ?? []) as CategoryRecord[],
        Array.from(new Set([...BUSINESS_TAG_FALLBACK, ...resolveBusinessTagOptions(tags.data)]))
      ),
    [accounts.data, categories.data, tags.data]
  )
  const lookupError =
    (accounts.isError && !accounts.data) ||
    (categories.isError && !categories.data) ||
    (tags.isError && !tags.data)
  useEffect(() => {
    if (!lookupError) {
      toast.dismiss(`proposal-lookup:${props.id}`)
      return
    }
    toast.error('Could not load account, category or tag choices.', {
      id: `proposal-lookup:${props.id}`,
      duration: Number.POSITIVE_INFINITY,
      action: (
        <Button
          size="xs"
          className="ml-auto"
          onClick={() => {
            void accounts.refetch()
            void categories.refetch()
            void tags.refetch()
          }}
        >
          Retry
        </Button>
      ),
    })
  }, [
    lookupError,
    accounts.refetch,
    categories.refetch,
    tags.refetch,
    props.id,
  ])
  const ready =
    !accounts.isPending &&
    !categories.isPending &&
    !tags.isPending
  return (
    <WorkbookPickerOptionsContext.Provider value={pickerOptions}>
      <WorkbookPanel {...props} lookup={lookup} ready={ready} lookupError={lookupError} />
    </WorkbookPickerOptionsContext.Provider>
  )
}

function WorkbookPanel({
  lookup,
  ready,
  lookupError,
  ...props
}: Props & { lookup: Lookup; ready: boolean; lookupError: boolean }) {
  const propsRef = useRef(props)
  propsRef.current = props
  const [initialGroups, setInitialGroups] = useState(() =>
    structuredClone(props.proposals.map((proposal) => proposal.proposalGroup))
  )
  const sheets = useMemo(() => proposalSheets(initialGroups), [initialGroups])
  const initialData = useMemo(
    () => proposalWorkbook({ group_id: props.id, title: props.name }, sheets, lookup),
    [props.id, props.name, sheets, lookup]
  )
  const baseline = useRef(sheets)
  const savedVersions = useRef(
    new Map(initialGroups.map((group) => [group.group_id, group.version]))
  )
  const handle = useRef<LedgerWorkbookHandle | null>(null)
  const inFlight = useRef<Promise<void> | null>(null)
  const autosave = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [saving, setSaving] = useState(false)
  const dirty = useRef(false)
  const [resetCount, setResetCount] = useState(0)
  const editable = props.proposals.some(
    (proposal) =>
      proposal.canAct &&
      !!proposal.onEditProposalGroupItem &&
      proposal.proposalGroup.items.some((item) => item.status === 'pending')
  )

  const reset = useCallback(() => {
    if (autosave.current) clearTimeout(autosave.current)
    const groups = structuredClone(
      propsRef.current.proposals.map((proposal) => proposal.proposalGroup)
    )
    baseline.current = proposalSheets(groups)
    savedVersions.current = new Map(groups.map((group) => [group.group_id, group.version]))
    setInitialGroups(groups)
    setResetCount((value) => value + 1)
    dirty.current = false
    toast.dismiss(`proposal-save:${props.id}`)
  }, [props.id])

  const flush = useCallback(async (): Promise<void> => {
    if (inFlight.current) return inFlight.current
    // No workbook means there cannot be local edits to save.
    const currentProps = propsRef.current
    const readOnly = !currentProps.proposals.some(
      (proposal) =>
        proposal.canAct &&
        proposal.onEditProposalGroupItem &&
        proposal.proposalGroup.items.some((item) => item.status === 'pending')
    )
    if (!handle.current || (readOnly && !dirty.current)) return
    const run = async () => {
      setSaving(true)
      try {
        const snapshot = await handle.current!.read()
        const changes = workbookPatches(snapshot, baseline.current, lookup)
        if (!changes.length) {
          dirty.current = false
          toast.dismiss(`proposal-save:${props.id}`)
          return
        }
        const currentGroups = new Map<string, ProposalGroupView>()
        let canonicalValuesChanged = false
        const baselineItems = new Map(
          baseline.current.flatMap((sheet) => sheet.items.map((item) => [item.item_id, item] as const))
        )
        const owners = new Map(
          propsRef.current.proposals.flatMap((proposal) =>
            proposal.proposalGroup.items.map((item) => [item.item_id, proposal] as const)
          )
        )
        for (const change of changes) {
          const owner = owners.get(change.itemId)
          if (!owner?.onEditProposalGroupItem || !owner.canAct)
            throw new Error('This proposal is read-only.')
          const groupId = owner.proposalGroup.group_id
          let current = currentGroups.get(groupId)
          if (!current) {
            current = (
              await customFetch<{ proposal_group: ProposalGroupView }>(
                `/agents/proposal-groups/${encodeURIComponent(groupId)}`
              )
            ).proposal_group
          }
          const before = baselineItems.get(change.itemId)!
          const remote = current.items.find((item) => item.item_id === change.itemId)
          if (!remote || remote.status !== 'pending')
            throw new Error('A proposal changed status. Reopen the table to review it.')
          const fieldPatch =
            before.action_type === 'revise_transaction'
              ? (change.patch.patch as Record<string, unknown>)
              : change.patch
          const remoteValues = proposalRowValues(remote)
          const beforeValues = proposalRowValues(before)
          for (const key of Object.keys(fieldPatch)) {
            if (
              JSON.stringify(remoteValues[key]) !==
              JSON.stringify(beforeValues[key])
            ) {
              throw new Error(
                `“${key}” changed in Chat while you were editing. Reopen the table to review the latest value.`
              )
            }
          }
          const savedGroup = await owner.onEditProposalGroupItem(
            owner.messageId,
            groupId,
            change.itemId,
            current.version,
            change.patch
          )
          if (!savedGroup)
            throw new Error('The edit did not return a saved proposal. Please retry.')
          current = savedGroup
          currentGroups.set(groupId, current)
          const saved = current.items.find((item) => item.item_id === change.itemId)
          if (
            !saved ||
            saved.current_revision.revision_id === remote.current_revision.revision_id
          ) {
            throw new Error('The edit was not saved. Your table is still open; please retry.')
          }
          const expectedValues = { ...beforeValues, ...fieldPatch }
          const savedValues = proposalRowValues(saved)
          canonicalValuesChanged ||= [
            ...new Set([...Object.keys(expectedValues), ...Object.keys(savedValues)]),
          ].some((key) => JSON.stringify(expectedValues[key]) !== JSON.stringify(savedValues[key]))
          // Update only acknowledged rows; successful edits survive a later row failure.
          before.current_revision = saved.current_revision
          savedVersions.current.set(groupId, current.version)
        }
        if (canonicalValuesChanged) {
          // A server normalization or concurrent edit to another field changes
          // the displayed data. It is not just an acknowledgement of this sheet.
          const groups = structuredClone(
            propsRef.current.proposals.map(
              ({ proposalGroup }) => currentGroups.get(proposalGroup.group_id) ?? proposalGroup
            )
          )
          baseline.current = proposalSheets(groups)
          setInitialGroups(groups)
        }
        dirty.current = false
        toast.dismiss(`proposal-save:${props.id}`)
      } catch (reason) {
        toast.error(reason instanceof Error ? reason.message : 'Could not save the table.', {
          id: `proposal-save:${props.id}`,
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
  }, [props.id, lookup, reset])

  useEffect(() => {
    const unregister = props.proposals.map(({ proposalGroup }) =>
      registerLedgerEditor(proposalGroup.group_id, async () => {
        await flush()
        const latest = propsRef.current.proposals.find(
          (proposal) => proposal.proposalGroup.group_id === proposalGroup.group_id
        )!.proposalGroup
        return Math.max(savedVersions.current.get(latest.group_id) ?? 0, latest.version)
      })
    )
    return () => unregister.forEach((remove) => remove())
  }, [props.proposals, flush])
  useEffect(
    () => () => {
      if (autosave.current) clearTimeout(autosave.current)
      toast.dismiss(`proposal-save:${props.id}`)
      toast.dismiss(`proposal-lookup:${props.id}`)
    },
    [props.id]
  )

  useEffect(() => {
    if (dirty.current || saving) return
    const groups = props.proposals.map((proposal) => proposal.proposalGroup)
    // React may still carry the pre-save projection while the save response has
    // already advanced our baseline. Never replace it with that older snapshot.
    if (groups.some((group) => group.version < (savedVersions.current.get(group.group_id) ?? 0)))
      return
    // A group version acknowledges persistence, not workbook identity. Successful
    // saves already advance these row revisions. Only changed rows/status/order
    // require a new snapshot; an acknowledgement must preserve selection and undo.
    if (
      groups.length === initialGroups.length &&
      groups.every((group, index) => {
        const initial = initialGroups[index]
        return (
          group.group_id === initial.group_id &&
          (group.version === initial.version ||
            (group.items.length === initial.items.length &&
              group.items.every((item, itemIndex) => {
                const before = initial.items[itemIndex]
                return (
                  item.item_id === before.item_id &&
                  item.action_type === before.action_type &&
                  item.display_order === before.display_order &&
                  item.status === before.status &&
                  item.current_revision.revision_id === before.current_revision.revision_id
                )
              })))
        )
      })
    )
      return
    const nextGroups = structuredClone(groups)
    baseline.current = proposalSheets(nextGroups)
    savedVersions.current = new Map(groups.map((group) => [group.group_id, group.version]))
    setInitialGroups(nextGroups)
  }, [props.proposals, initialGroups, saving])

  return (
    <div className="relative min-h-0 flex-1">
      {!ready && !lookupError && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
          <RunningSpinner className="size-4" />
        </div>
      )}
      {lookupError && <p role="alert">Could not load choices. Use Retry to try again.</p>}
      {ready && !lookupError && (
        <LedgerWorkbook
          key={`${initialGroups.map((group) => `${group.group_id}:${group.version}`).join(',')}:${resetCount}`}
          initialData={initialData}
          sheets={sheets}
          lookup={lookup}
          editable={editable && !saving}
          active={props.active}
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
