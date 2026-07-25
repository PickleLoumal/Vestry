import { Skeleton } from '@/components/ui/skeleton'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import type { DreamProfileResponse } from '@/hooks/useCuratedMemory'
import { Alert02Icon, BookOpen02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import ReactMarkdown from 'react-markdown'
import { Link } from 'react-router-dom'
import remarkGfm from 'remark-gfm'

interface DreamProfilePreviewProps {
  profile: DreamProfileResponse | null
  isLoading: boolean
  error: unknown
}

export function DreamProfilePreview({
  profile,
  isLoading,
  error,
}: DreamProfilePreviewProps) {
  const showContentFade = !isLoading && !error && Boolean(profile?.content_markdown)

  return (
    <VestryCard className="group relative max-h-44 transition-shadow hover:shadow-[0_0_0_1px_rgba(0,0,0,0.025),0_10px_22px_rgba(0,0,0,0.04)]">
      <Link
        to="/settings/memory/dream"
        className="block p-5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring/40"
        data-testid="dream-profile-preview"
        aria-label="Open Dream profile"
      >
        <div className="mb-4 flex items-center">
          <div className="flex min-w-0 items-center gap-2">
            <HugeiconsIcon
              icon={BookOpen02Icon}
              size={16}
              strokeWidth={1.7}
              className="shrink-0 text-zinc-500"
              aria-hidden
            />
            {isLoading ? (
              <Skeleton className="h-4 w-36" />
            ) : (
              <span className="truncate text-sm font-medium text-zinc-950">
                {profile?.title || 'Financial profile'}
              </span>
            )}
          </div>
        </div>

        {isLoading ? (
          <div className="space-y-3" aria-label="Loading Dream profile">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-4/5" />
          </div>
        ) : error ? (
          <div className="flex min-h-8 items-center justify-center py-3">
            <VestryStatusPill
              icon={<HugeiconsIcon icon={Alert02Icon} size={12} strokeWidth={1.7} aria-hidden />}
            >
              Dream profile temporarily unavailable
            </VestryStatusPill>
          </div>
        ) : (
          <div>
            {profile?.content_markdown ? (
              <div className="prose prose-sm prose-zinc max-w-none text-sm leading-6 text-zinc-700 [&_h1]:text-base [&_h2]:text-sm [&_h3]:text-sm">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{profile.content_markdown}</ReactMarkdown>
              </div>
            ) : (
              <p className="text-sm leading-6 text-zinc-500">
                Your Dream profile will appear here as Vestry learns what matters to you.
              </p>
            )}
          </div>
        )}
      </Link>

      {showContentFade ? (
        <div
          className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-b from-white/0 via-white/90 to-white"
          aria-hidden="true"
        />
      ) : null}
    </VestryCard>
  )
}
