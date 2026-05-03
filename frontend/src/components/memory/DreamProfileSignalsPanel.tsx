import { Skeleton } from '@/components/ui/skeleton'
import { useProfileSignals } from '@/hooks/useCuratedMemory'
import { AdminApiError } from '@/lib/adminClient'

export interface DreamProfileSignalsPanelProps {
  userId: string | null
}

type ProfileSignalsData = NonNullable<ReturnType<typeof useProfileSignals>['data']>
type ProfileCandidate = ProfileSignalsData['candidates'][number]
type ProfileSignal = ProfileSignalsData['signals'][number]

function formatScore(value: number): string {
  return value.toFixed(2)
}

function ProfileCandidatesList({ candidates }: { candidates: ProfileCandidate[] }) {
  if (candidates.length === 0) return null

  return (
    <div className="space-y-2">
      <div className="text-[11px] font-medium text-zinc-500">
        candidates <span className="tabular-nums text-zinc-700">({candidates.length})</span>
      </div>
      {candidates.map((candidate) => (
        <div
          key={`${candidate.signal_key}-${candidate.wording}`}
          className="border-t border-zinc-100 pt-2 first:border-t-0 first:pt-0"
        >
          <div className="text-sm text-zinc-900">{candidate.label}</div>
          <div className="mt-1 text-[12px] text-zinc-600">{candidate.wording}</div>
          <div className="mt-1 flex flex-wrap gap-3 text-[11px] text-zinc-500">
            <span className="font-mono tracking-tight">{candidate.signal_key}</span>
            <span className="tabular-nums">{candidate.evidence_count} evidence rows</span>
            <span className="tabular-nums">confidence {formatScore(candidate.confidence)}</span>
          </div>
        </div>
      ))}
    </div>
  )
}

function PendingSignalsList({ signals }: { signals: ProfileSignal[] }) {
  if (signals.length === 0) return null

  return (
    <div className="space-y-2">
      <div className="text-[11px] font-medium text-zinc-500">
        pending signals <span className="tabular-nums text-zinc-700">({signals.length})</span>
      </div>
      {signals.slice(0, 5).map((signal) => (
        <div
          key={signal.id ?? `${signal.signal_key}-${signal.source_id}`}
          className="flex items-baseline justify-between gap-3 text-[12px]"
        >
          <span className="min-w-0 truncate text-zinc-700">{signal.label}</span>
          <span className="shrink-0 font-mono text-[11px] text-zinc-500 tracking-tight">
            {signal.signal_key}
          </span>
        </div>
      ))}
    </div>
  )
}

function ProfileSignalsContent({
  isLoading,
  error,
  candidates,
  pendingSignals,
}: {
  isLoading: boolean
  error: unknown
  candidates: ProfileCandidate[]
  pendingSignals: ProfileSignal[]
}) {
  if (isLoading) {
    return (
      <div className="space-y-2">
        <Skeleton className="h-12 w-full" />
        <Skeleton className="h-12 w-full" />
      </div>
    )
  }

  if (error) {
    return (
      <div className="text-[12px] text-red-800">
        {error instanceof AdminApiError ? error.message : 'Failed to load profile signals.'}
      </div>
    )
  }

  if (candidates.length === 0 && pendingSignals.length === 0) {
    return <div className="text-sm text-zinc-500">No pending profile candidates.</div>
  }

  return (
    <div className="space-y-4">
      <ProfileCandidatesList candidates={candidates} />
      <PendingSignalsList signals={pendingSignals} />
    </div>
  )
}

export function DreamProfileSignalsPanel({ userId }: DreamProfileSignalsPanelProps) {
  const profile = useProfileSignals({ user_id: userId, limit: 20 }, { enabled: Boolean(userId) })
  const candidates = profile.data?.candidates ?? []
  const pendingSignals = (profile.data?.signals ?? []).filter((signal) => !signal.consolidated_at)

  return (
    <section className="space-y-3" data-testid="dream-profile-signals">
      <div>
        <h3 className="text-sm font-medium text-zinc-900">Profile signals</h3>
        <p className="text-[12px] text-zinc-500">
          Pending evidence Dream can fold into user_profile.
        </p>
      </div>

      <ProfileSignalsContent
        isLoading={profile.isLoading}
        error={profile.error}
        candidates={candidates}
        pendingSignals={pendingSignals}
      />
    </section>
  )
}
