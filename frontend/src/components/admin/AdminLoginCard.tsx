/**
 * AdminLoginCard (PR C)
 *
 * Inline login form rendered by `RequireAdmin` when the visitor has no
 * session. Intentionally not a route — keeps the mental model "you're
 * still on /memory, just gated" rather than yanking people to /login.
 *
 * The token field is `type="password"` because we'd rather have password
 * managers offer to autofill / save the admin token than have it sit in
 * plain text on screen.
 */

import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/Card'
import { Input } from '@/components/ui/Input'
import { useAdminAuth } from '@/contexts/AdminAuthContext'
import { type FormEvent, useId, useState } from 'react'

export interface AdminLoginCardProps {
  /** Headline; default is appropriate for `/memory`. */
  title?: string
  /** Description text under the title. */
  description?: string
  /** Class name forwarded to the card root. */
  className?: string
}

export function AdminLoginCard({
  title = 'Admin access required',
  description = 'Enter your Vestry admin token to manage curated memory and other operator surfaces.',
  className,
}: AdminLoginCardProps) {
  const { login, status, error } = useAdminAuth()
  const [token, setToken] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const tokenInputId = useId()

  const expired = status === 'expired'

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!token.trim() || submitting) return
    setSubmitting(true)
    try {
      await login(token.trim())
      setToken('')
    } catch {
      // The error message is surfaced via `error` from context.
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Card className={className} data-testid="admin-login-card">
      <CardHeader>
        <CardTitle className="text-lg">{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent>
        <form className="flex flex-col gap-3" onSubmit={handleSubmit}>
          {expired ? (
            <p className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              Your admin session expired. Sign in again to continue.
            </p>
          ) : null}
          <div className="flex flex-col gap-1.5 text-sm">
            <label htmlFor={tokenInputId} className="text-zinc-700">
              Admin token
            </label>
            <Input
              id={tokenInputId}
              type="password"
              autoComplete="current-password"
              name="vestry-admin-token"
              placeholder="VESTRY_API_TOKEN"
              value={token}
              onChange={(event) => setToken(event.target.value)}
              disabled={submitting}
              aria-invalid={Boolean(error)}
              data-testid="admin-login-token"
            />
          </div>
          {error ? (
            <p className="text-xs text-red-600" role="alert" data-testid="admin-login-error">
              {error}
            </p>
          ) : null}
          <Button type="submit" disabled={submitting || token.trim().length === 0}>
            {submitting ? 'Signing in…' : 'Sign in'}
          </Button>
        </form>
      </CardContent>
    </Card>
  )
}
