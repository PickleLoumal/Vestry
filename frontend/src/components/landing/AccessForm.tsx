import { type FormEvent, useState } from 'react'
import { getApiBaseUrl } from '@/shared/api/runtime'

export const CONTACT_EMAIL = 'hello@vestry.app'

type Status = 'idle' | 'submitting' | 'success' | 'error'

/**
 * Inline "Request access" capture. Posts the email to the public
 * `/landing/access-requests` endpoint (idempotent by normalized email) and
 * reflects success / already-registered / error states. The CTA label stays
 * "Request access"; the alpha list is still onboarded by hand.
 */
export function AccessForm({
  id,
  centered = false,
  source = 'landing',
  showDirectEmail = true,
}: {
  id: string
  centered?: boolean
  source?: string
  showDirectEmail?: boolean
}) {
  const [email, setEmail] = useState('')
  const [status, setStatus] = useState<Status>('idle')
  const [message, setMessage] = useState('')

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    const trimmed = email.trim()
    if (!trimmed || status === 'submitting') return

    setStatus('submitting')
    try {
      const res = await fetch(`${getApiBaseUrl()}/landing/access-requests`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: trimmed, source }),
      })

      if (!res.ok) {
        if (res.status === 422) {
          setStatus('error')
          setMessage('That email doesn’t look right — mind checking it?')
          return
        }
        throw new Error(`Request failed: ${res.status}`)
      }

      const data = (await res.json().catch(() => ({}))) as Record<string, unknown>
      const alreadyRegistered = data.already_registered === true
      setStatus('success')
      setMessage(
        alreadyRegistered
          ? 'You’re already on the list — we reply in small batches.'
          : `You’re on the list — we reply from ${CONTACT_EMAIL} in small batches.`
      )
    } catch {
      setStatus('error')
      setMessage('Something went wrong on our end. Try again, or email us directly.')
    }
  }

  if (status === 'success') {
    return (
      <output
        className={`flex items-center gap-2.5 py-3 ${centered ? 'justify-center' : ''}`}
        aria-live="polite"
      >
        <span className="w-1.5 h-1.5 rounded-full bg-emerald-600/80" />
        <span className="text-[14px] text-zinc-900 tracking-tight">{message}</span>
      </output>
    )
  }

  const submitting = status === 'submitting'

  return (
    <form
      onSubmit={handleSubmit}
      className={`w-full max-w-[500px] ${centered ? 'mx-auto text-center' : ''}`}
    >
      <div className="relative inline-flex w-full max-w-[500px] flex-col items-center gap-y-2 rounded-xl border border-[rgba(33,33,33,0.1)] bg-transparent md:h-[62px] md:flex-row md:gap-x-1 md:gap-y-0 md:bg-white">
        <input
          id={id}
          type="email"
          required
          value={email}
          disabled={submitting}
          onChange={(e) => {
            setEmail(e.target.value)
            if (status === 'error') setStatus('idle')
          }}
          placeholder="What’s your work email?"
          aria-label="Email"
          className="h-[43px] w-full min-w-0 shrink-0 rounded-[6px] border-0 bg-white px-4 text-center text-[15px] leading-[22px] text-zinc-950 tracking-tight placeholder:text-zinc-500 transition-colors focus:outline-none disabled:opacity-60 md:h-[60px] md:w-auto md:flex-1 md:shrink md:rounded-[10px] md:bg-transparent md:pl-6 md:pr-4 md:text-left md:text-[16px]"
        />
        <div className="w-full shrink-0 whitespace-nowrap md:relative md:right-1 md:w-[176px]">
          <button
            type="submit"
            disabled={submitting}
            aria-busy={submitting}
            className="flex h-[42px] w-full items-center justify-center rounded-md bg-zinc-950 px-4 text-center text-[15px] leading-[10.8px] text-white tracking-tight transition-colors duration-300 hover:bg-zinc-800 disabled:opacity-60 md:h-[43px] lg:h-[51px] lg:px-5 lg:text-[16px]"
          >
            {submitting ? 'Sending…' : 'Request access'}
          </button>
        </div>
      </div>
      {status === 'error' ? (
        <p className={`mt-2.5 text-[12px] text-rose-600 tracking-tight ${centered ? '' : ''}`}>
          {message}{' '}
          <a
            href={`mailto:${CONTACT_EMAIL}`}
            className="underline decoration-rose-300 underline-offset-2 hover:text-rose-700 transition-colors"
          >
            {CONTACT_EMAIL}
          </a>
        </p>
      ) : showDirectEmail ? (
        <p className="mt-2.5 text-[12px] text-zinc-400 tracking-tight">
          or email us directly:{' '}
          <a
            href={`mailto:${CONTACT_EMAIL}`}
            className="text-zinc-500 underline decoration-zinc-300 underline-offset-2 hover:text-zinc-900 transition-colors"
          >
            {CONTACT_EMAIL}
          </a>
        </p>
      ) : null}
    </form>
  )
}
