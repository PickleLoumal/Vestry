import { Skeleton } from '@/components/ui/skeleton'
import { VestryCard } from '@/components/ui/VestryCard'
import { VestryStatusPill } from '@/components/ui/VestryStatusPill'
import { answerPresentation } from '@/components/widgets/answerPresentation'
import type { DreamProfileResponse } from '@/hooks/useDreamProfile'
import { Alert02Icon, BookOpen02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ReactNode } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import { Link } from 'react-router'
import remarkGfm from 'remark-gfm'

const DREAM_PREVIEW_MARKDOWN: Components = {
  h1: ({ children }) => <h1 className={answerPresentation.heading1}>{children}</h1>,
  h2: ({ children }) => <h2 className={answerPresentation.heading2}>{children}</h2>,
  h3: ({ children }) => <h3 className={answerPresentation.heading3}>{children}</h3>,
  h4: ({ children }) => <h4 className={answerPresentation.heading4}>{children}</h4>,
  p: ({ children }) => <p className={answerPresentation.paragraph}>{children}</p>,
  a: ({ children, href }) => (
    <a href={href} className={answerPresentation.link}>
      {children}
    </a>
  ),
  ul: ({ children }) => <ul className={`${answerPresentation.list} list-disc`}>{children}</ul>,
  ol: ({ children }) => <ol className={`${answerPresentation.list} list-decimal`}>{children}</ol>,
  li: ({ children }) => <li className={answerPresentation.listItem}>{children}</li>,
  blockquote: ({ children }) => (
    <blockquote className={answerPresentation.blockquote}>{children}</blockquote>
  ),
}

const PreviewMarkdown = ({ children }: { children: ReactNode }) => (
  <div className={answerPresentation.article}>{children}</div>
)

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
    <VestryCard className="group relative max-h-44 transition-shadow hover:shadow-[0_0_0_1px_rgb(var(--surface-edge-rgb)/0.025),0_10px_22px_rgba(0,0,0,calc(0.04*var(--shadow-strength)))]">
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
              className="shrink-0 text-muted-foreground"
              aria-hidden
            />
            {isLoading ? (
              <Skeleton className="h-4 w-36" />
            ) : (
              <span className="truncate text-sm font-medium text-foreground">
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
              <PreviewMarkdown>
                <ReactMarkdown remarkPlugins={[remarkGfm]} components={DREAM_PREVIEW_MARKDOWN}>
                  {profile.content_markdown}
                </ReactMarkdown>
              </PreviewMarkdown>
            ) : (
              <p className="text-sm leading-6 text-muted-foreground">
                Your Dream profile will appear here as Vestry learns what matters to you.
              </p>
            )}
          </div>
        )}
      </Link>

      {showContentFade ? (
        <div
          className="pointer-events-none absolute inset-x-0 bottom-0 h-16 bg-gradient-to-b from-background/0 via-background/90 to-background"
          aria-hidden="true"
        />
      ) : null}
    </VestryCard>
  )
}
