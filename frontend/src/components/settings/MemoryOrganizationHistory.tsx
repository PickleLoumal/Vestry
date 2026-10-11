import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { SidebarDisclosure } from '@/components/layout/SidebarDisclosure'
import { SETTINGS_FIELDS } from '@/components/layout/settingsNavigation'
import { MemoryTopicDiff } from '@/components/memory/MemoryTopicDiff'
import { countDiffLines } from '@/components/memory/memoryDiffPresentation'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import {
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { userClient } from '@/lib/userClient'
import type { WikiOrganizationHistory } from '@/shared/api/generated/model'
import { HugeiconsIcon } from '@hugeicons/react'
import { getSingularPatch } from '@pierre/diffs'
import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useMemo, useRef, useState } from 'react'

function activityLabel(record: WikiOrganizationHistory, updating: boolean) {
  switch (record.stage) {
    case 'completed':
      return null
    case 'failed':
      return 'Failed'
    case 'cancelled':
      return 'Stopped'
    case 'queued':
      return 'Waiting'
    default:
      return updating ? record.commentary?.trim() || null : 'Interrupted'
  }
}

function HistoryRecord({
  record,
  updating,
}: { record: WikiOrganizationHistory; updating: boolean }) {
  const [open, setOpen] = useState(false)
  const contentId = useId()
  const date = new Date(record.started_at * 1000)
  const files = useMemo(
    () =>
      (record.changes ?? []).map((change) => ({ change, fileDiff: getSingularPatch(change.diff) })),
    [record.changes]
  )
  const fileCount = new Set(files.map(({ change }) => change.id)).size
  const counts = files.reduce(
    (total, { fileDiff }) => {
      const lines = countDiffLines(fileDiff)
      return {
        additions: total.additions + lines.additions,
        deletions: total.deletions + lines.deletions,
      }
    },
    { additions: 0, deletions: 0 }
  )
  const activity = activityLabel(record, updating)
  const hasDetails =
    files.length > 0 ||
    Object.keys(record.failed_topics ?? {}).length > 0 ||
    (record.stage === 'failed' && Boolean(record.detail))
  return (
    <div className="p-4">
      <button
        type="button"
        disabled={!hasDetails}
        aria-expanded={hasDetails ? open : undefined}
        aria-controls={hasDetails ? contentId : undefined}
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center justify-between gap-3 text-left text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong"
      >
        <span className="inline-flex flex-wrap items-center gap-x-3 gap-y-1">
          <time dateTime={date.toISOString()}>{date.toLocaleString()}</time>
          <span className="inline-flex items-center gap-1.5 text-muted-foreground">
            <span>
              {fileCount} {fileCount === 1 ? 'file' : 'files'} changed
            </span>
            <span className="tabular-nums text-emerald-ink">+{counts.additions}</span>
            <span className="tabular-nums text-red-ink">−{counts.deletions}</span>
          </span>
          {activity && <span className="text-muted-foreground">{activity}</span>}
        </span>
        {hasDetails && (
          <HugeiconsIcon
            icon={ArrowRight01Icon}
            size={14}
            strokeWidth={1.5}
            className={`shrink-0 text-muted-foreground transition-transform ${open ? 'rotate-90' : ''}`}
            aria-hidden
          />
        )}
      </button>
      <SidebarDisclosure id={contentId} open={open}>
        <div className="space-y-3 pt-3">
          {record.stage === 'failed' && record.detail && (
            <p className="text-sm text-muted-foreground">{record.detail}</p>
          )}
          {files.map(({ change, fileDiff }, index) => (
            <MemoryTopicDiff key={`${change.id}:${index}`} change={change} fileDiff={fileDiff} />
          ))}
          {Object.entries(record.failed_topics ?? {}).map(([id, reason]) => (
            <p key={id} className="text-sm text-muted-foreground">
              Not updated · {id}: {reason}
            </p>
          ))}
        </div>
      </SidebarDisclosure>
    </div>
  )
}

export function MemoryOrganizationHistory({ updating }: { updating: boolean }) {
  const { me } = useUserAuth()
  const query = useQuery({
    queryKey: ['memory-organization-history', 'git-diff', me?.id],
    queryFn: ({ signal }) =>
      userClient.get<WikiOrganizationHistory[]>('/memory/organization-history', { signal }),
    enabled: Boolean(me),
    refetchInterval: updating ? 2000 : false,
  })
  const previousUpdating = useRef(updating)
  const { refetch } = query
  useEffect(() => {
    if (previousUpdating.current === updating) return
    previousUpdating.current = updating
    void refetch()
  }, [updating, refetch])
  return (
    <section id={SETTINGS_FIELDS.history.id} tabIndex={-1} className="settings-target space-y-3">
      <SettingsSectionTitle>{SETTINGS_FIELDS.history.text}</SettingsSectionTitle>
      {query.error && query.data ? (
        <p role="alert" className="text-sm text-destructive">
          Could not refresh organization history.
        </p>
      ) : null}
      <div className={`${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`}>
        {query.isPending ? (
          <p className="p-4 text-sm text-muted-foreground">Loading history…</p>
        ) : query.error && !query.data ? (
          <p role="alert" className="p-4 text-sm text-destructive">
            Could not load organization history.
          </p>
        ) : !query.data?.length ? (
          <p className="p-4 text-sm text-muted-foreground">
            Your next memory update will appear here.
          </p>
        ) : (
          query.data.map((record) => (
            <HistoryRecord key={record.id} record={record} updating={updating} />
          ))
        )}
      </div>
    </section>
  )
}
