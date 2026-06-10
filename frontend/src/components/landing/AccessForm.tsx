import { type FormEvent, useState } from 'react'

export const CONTACT_EMAIL = 'hello@vestry.app'

/**
 * Ramp-style inline email capture. Stub — the alpha list is curated by hand,
 * so submission flips to a confirmation instead of posting anywhere.
 */
export function AccessForm({ id, centered = false }: { id: string; centered?: boolean }) {
  const [email, setEmail] = useState('')
  const [submitted, setSubmitted] = useState(false)

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault()
    if (!email.trim()) return
    setSubmitted(true)
  }

  if (submitted) {
    return (
      <div className={`flex items-center gap-2.5 py-3 ${centered ? 'justify-center' : ''}`}>
        <span className="w-1.5 h-1.5 rounded-full bg-emerald-600/80" />
        <span className="text-[14px] text-zinc-900 tracking-tight">
          You’re on the list — we reply from {CONTACT_EMAIL} in small batches.
        </span>
      </div>
    )
  }

  return (
    <form
      onSubmit={handleSubmit}
      className={`w-full max-w-[440px] ${centered ? 'mx-auto text-center' : ''}`}
    >
      <div className="flex gap-2">
        <input
          id={id}
          type="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="Email"
          aria-label="Email"
          className="flex-1 min-w-0 bg-white border border-zinc-300 rounded-lg px-4 py-3 text-[14px] text-zinc-900 tracking-tight placeholder:text-zinc-400 focus:outline-none focus:border-zinc-900 transition-colors"
        />
        <button
          type="submit"
          className="shrink-0 px-5 py-3 bg-zinc-950 text-white text-[14px] tracking-tight rounded-lg hover:bg-zinc-800 transition-colors duration-200"
        >
          Request access
        </button>
      </div>
      <p className="mt-2.5 text-[12px] text-zinc-400 tracking-tight">
        or email us directly:{' '}
        <a
          href={`mailto:${CONTACT_EMAIL}`}
          className="text-zinc-500 underline decoration-zinc-300 underline-offset-2 hover:text-zinc-900 transition-colors"
        >
          {CONTACT_EMAIL}
        </a>
      </p>
    </form>
  )
}
