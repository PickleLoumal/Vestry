/**
 * RequireAdmin (PR C)
 *
 * Gate component for admin-only routes. While the auth probe is running we
 * show a centered skeleton; if the visitor isn't authed we render the
 * login card *inline* (no redirect, single-page mental model).
 *
 * Pure shell — does not know anything about memory or curation. Any future
 * admin surface (skill console, dream debugger, etc.) can wrap itself with
 * `<RequireAdmin>`.
 */

import { Skeleton } from '@/components/ui/skeleton'
import { useAdminAuth } from '@/contexts/AdminAuthContext'
import type { ReactNode } from 'react'
import { AdminLoginCard } from './AdminLoginCard'

export interface RequireAdminProps {
  children: ReactNode
  /** Optional gate on a feature flag from /admin/auth/me, e.g. `'curated_enabled'`. */
  requireFlag?: 'curated_enabled' | 'dream_enabled'
  /** Custom title forwarded to the inline login card. */
  loginTitle?: string
  /** Custom description forwarded to the inline login card. */
  loginDescription?: string
}

function CenterFrame({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-full w-full items-center justify-center px-4 py-12">
      <div className="w-full max-w-md">{children}</div>
    </div>
  )
}

function LoadingState() {
  return (
    <CenterFrame>
      <div className="space-y-3" data-testid="admin-auth-loading">
        <Skeleton className="h-6 w-1/3" />
        <Skeleton className="h-4 w-2/3" />
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-10 w-full" />
      </div>
    </CenterFrame>
  )
}

function FeatureDisabled({ flag }: { flag: NonNullable<RequireAdminProps['requireFlag']> }) {
  // Soft-fail copy — surfaces *why* the section is missing instead of just
  // 404'ing the route.
  const label = flag === 'curated_enabled' ? 'Curated memory' : 'Dream consolidation'
  return (
    <CenterFrame>
      <div
        className="rounded-md border border-zinc-200 bg-white p-6 text-sm text-zinc-700"
        data-testid="admin-feature-disabled"
      >
        <p className="font-medium text-zinc-900">{label} is disabled</p>
        <p className="mt-1 text-xs text-zinc-500">
          Set the corresponding feature flag in the server configuration to enable this surface.
        </p>
      </div>
    </CenterFrame>
  )
}

export function RequireAdmin({
  children,
  requireFlag,
  loginTitle,
  loginDescription,
}: RequireAdminProps) {
  const { status, me } = useAdminAuth()

  if (status === 'loading') {
    return <LoadingState />
  }

  if (status !== 'authed') {
    return (
      <CenterFrame>
        <AdminLoginCard title={loginTitle} description={loginDescription} />
      </CenterFrame>
    )
  }

  if (requireFlag && me && !me[requireFlag]) {
    return <FeatureDisabled flag={requireFlag} />
  }

  return <>{children}</>
}
