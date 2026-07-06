import { VestryLogo } from '@/components/brand/VestryLogo'
import { Button } from '@/components/ui/Button'
import { Input } from '@/components/ui/Input'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { Eye, EyeOff } from 'lucide-react'
import { type FormEvent, useId, useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'

const CONTACT_EMAIL = 'hello@vestry.app'

function VestryMark() {
  return (
    <span className="flex size-8 items-center justify-center rounded-full bg-white">
      <VestryLogo className="size-6" />
    </span>
  )
}

export function LoginPage() {
  const { status, login, error } = useUserAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const emailId = useId()
  const passwordId = useId()
  const navigate = useNavigate()
  const location = useLocation()
  const from =
    (location.state as { from?: { pathname?: string } } | null)?.from?.pathname || '/chat'

  if (status === 'authed') return <Navigate to={from} replace />

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!email.trim() || password.length < 8 || submitting) return
    setSubmitting(true)
    try {
      await login(email.trim(), password)
      navigate(from, { replace: true })
    } catch {
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="relative grid min-h-screen w-full overflow-hidden bg-zinc-950 font-sans text-white lg:grid-cols-[1.08fr_0.92fr]">
      <img
        src="/login-background.png"
        alt=""
        className="pointer-events-none absolute inset-0 h-full w-full object-cover opacity-90"
      />
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-r from-zinc-950/10 via-zinc-950/45 to-zinc-950/90" />
      <div className="pointer-events-none absolute inset-y-0 right-0 w-full bg-gradient-to-r from-transparent via-zinc-950/20 to-zinc-950/72 lg:w-[58%]" />
      <div className="pointer-events-none absolute inset-y-0 right-0 hidden w-[70%] bg-gradient-to-r from-transparent via-zinc-950/18 to-zinc-950/54 backdrop-blur-xl [mask-image:linear-gradient(to_right,transparent,black_34%,black_100%)] lg:block" />
      <div className="pointer-events-none absolute inset-y-0 right-0 hidden w-[54%] bg-gradient-to-r from-transparent via-white/[0.025] to-white/[0.045] backdrop-blur-2xl [mask-image:linear-gradient(to_right,transparent,black_40%,black_100%)] lg:block" />

      <aside className="relative z-10 hidden overflow-hidden lg:block">
        <div className="relative z-10 flex h-full flex-col justify-end px-10 pb-28 pt-10 xl:px-14 xl:pb-36 xl:pt-14">
          <div className="max-w-[26rem]">
            <div className="mb-5 flex items-center text-[13px] tracking-tight text-white/55">
              Vestry Intelligence
            </div>
            <h1 className="max-w-[15ch] text-[40px] font-medium leading-[1.04] tracking-[-0.03em] text-balance text-white xl:text-[48px]">
              Your money brain, always within reach.
            </h1>
          </div>
        </div>
      </aside>

      <section className="electron-no-drag pointer-events-auto relative z-10 flex min-h-screen items-center justify-center px-6 py-12 sm:px-10 lg:px-14 xl:px-20">
        <div className="w-full max-w-md">
          <div className="mb-10 flex items-center justify-between lg:hidden">
            <div className="flex items-center gap-2.5 text-[16px] font-medium tracking-tight text-white">
              <VestryMark />
              Vestry
            </div>
            <a
              href="/"
              className="text-[13px] tracking-tight text-white/55 transition-colors hover:text-white"
            >
              Home
            </a>
          </div>

          <div className="mb-8">
            <h2 className="text-[30px] font-medium leading-[1.1] tracking-[-0.025em] text-white sm:text-[34px]">
              Sign in
            </h2>
            <p className="mt-3 text-[15px] leading-[1.6] tracking-[-0.01em] text-white/58">
              Use your Vestry email and password to reopen your workspace.
            </p>
          </div>

          <form className="space-y-5" onSubmit={handleSubmit}>
            <div className="space-y-2">
              <label
                htmlFor={emailId}
                className="block text-[13px] font-medium tracking-tight text-white/72"
              >
                Email
              </label>
              <Input
                id={emailId}
                type="email"
                autoComplete="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                disabled={submitting}
                className="h-12 rounded-xl border-white/20 bg-white/10 px-4 text-[15px] tracking-tight text-white shadow-inner shadow-white/5 transition-colors placeholder:text-white/38 focus-visible:border-white/70 focus-visible:ring-2 focus-visible:ring-white/18 focus-visible:ring-offset-0 disabled:bg-white/5"
                placeholder="you@company.com"
              />
            </div>

            <div className="space-y-2">
              <label
                htmlFor={passwordId}
                className="block text-[13px] font-medium tracking-tight text-white/72"
              >
                Password
              </label>
              <div className="relative">
                <Input
                  id={passwordId}
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  disabled={submitting}
                  className="h-12 rounded-xl border-white/20 bg-white/10 px-4 pr-12 text-[15px] tracking-tight text-white shadow-inner shadow-white/5 transition-colors placeholder:text-white/38 focus-visible:border-white/70 focus-visible:ring-2 focus-visible:ring-white/18 focus-visible:ring-offset-0 disabled:bg-white/5"
                  placeholder="Enter your password"
                />
                <button
                  type="button"
                  className="absolute inset-y-0 right-0 flex w-12 items-center justify-center rounded-r-xl text-white/45 transition-colors hover:text-white/80 focus-visible:text-white focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50"
                  onClick={() => setShowPassword((visible) => !visible)}
                  disabled={submitting}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  aria-pressed={showPassword}
                >
                  {showPassword ? (
                    <Eye size={18} strokeWidth={1.75} aria-hidden />
                  ) : (
                    <EyeOff size={18} strokeWidth={1.75} aria-hidden />
                  )}
                </button>
              </div>
            </div>

            {error ? (
              <p className="rounded-xl border border-red-300/25 bg-red-950/35 px-4 py-3 text-[14px] tracking-tight text-red-100">
                {error}
              </p>
            ) : null}

            <Button
              type="submit"
              className="h-12 w-full rounded-xl bg-white text-[15px] font-medium text-zinc-950 shadow-[0_18px_40px_-18px_rgba(255,255,255,0.72)] transition-all hover:-translate-y-0.5 hover:bg-white/88 active:translate-y-0 disabled:translate-y-0 disabled:opacity-50 disabled:shadow-none"
              disabled={submitting || password.length < 8}
            >
              {submitting ? 'Signing in…' : 'Continue'}
            </Button>
          </form>

          <p className="mt-8 text-[13px] tracking-tight text-white/40">
            Trouble signing in? Reach us at{' '}
            <a
              href={`mailto:${CONTACT_EMAIL}`}
              className="text-white/70 underline decoration-white/30 underline-offset-2 transition-colors hover:text-white"
            >
              {CONTACT_EMAIL}
            </a>
          </p>
        </div>
      </section>
    </main>
  )
}
