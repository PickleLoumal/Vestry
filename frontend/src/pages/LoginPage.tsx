import { VestryLogo } from '@/components/brand/VestryLogo'
import { Input } from '@/components/ui/Input'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { cn } from '@/lib/utils'
import { ViewIcon, ViewOffSlashIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import {
  type ButtonHTMLAttributes,
  type FormEvent,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'

type Step = 'methods' | 'email' | 'password'

/**
 * Linear login step switch (probed via WAAPI on linear.app/login):
 * exit  opacity 1→0 + scale(1→0.98), 200ms ease-in-out
 * enter opacity 0→1 + scale(0.98→1), 200ms ease-in-out
 * No blur, no translateY on step changes.
 */
const STEP_EASE = 'easeInOut' as const
const STEP_DURATION = 0.2

/** Fields: quiet ring only. Pills: same ring + a tight 1px soft lift (no wide spread). */
const FIELD_SHADOW = 'shadow-[0_0_0_1px_rgba(0,0,0,0.04)]'
const PILL_SHADOW =
  'shadow-[0_0_0_1px_rgba(0,0,0,0.04),0_1px_2px_rgba(0,0,0,0.04)]'
const PILL_SHADOW_HOVER =
  'hover:shadow-[0_0_0_1px_rgba(0,0,0,0.06),0_1px_2px_rgba(0,0,0,0.06)]'

function PillButton({ className, ...props }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button
      type="button"
      className={cn(
        'flex h-10 w-full items-center justify-center rounded-full border-0 bg-white px-5 text-[14px] font-medium tracking-tight text-zinc-900 transition-[transform,background-color,box-shadow] duration-150 ease-out',
        PILL_SHADOW,
        PILL_SHADOW_HOVER,
        'hover:bg-zinc-50',
        'active:scale-[0.96]',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/10 focus-visible:ring-offset-2 focus-visible:ring-offset-[#FBFBFC]',
        'disabled:pointer-events-none disabled:opacity-50',
        className
      )}
      {...props}
    />
  )
}

function stepMotion(reduceMotion: boolean) {
  const duration = reduceMotion ? 0.12 : STEP_DURATION
  return {
    initial: {
      opacity: 0,
      scale: reduceMotion ? 1 : 0.98,
    },
    animate: {
      opacity: 1,
      scale: 1,
      transition: {
        duration,
        ease: STEP_EASE,
      },
    },
    exit: {
      opacity: 0,
      scale: reduceMotion ? 1 : 0.98,
      transition: {
        duration,
        ease: STEP_EASE,
      },
    },
  }
}

export function LoginPage() {
  const { status, login, error } = useUserAuth()
  const [step, setStep] = useState<Step>('methods')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const emailId = useId()
  const passwordId = useId()
  const emailRef = useRef<HTMLInputElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)
  const reduceMotion = useReducedMotion() ?? false
  const navigate = useNavigate()
  const location = useLocation()
  const from =
    (location.state as { from?: { pathname?: string } } | null)?.from?.pathname || '/chat'

  useEffect(() => {
    if (step === 'email') {
      emailRef.current?.focus()
      return
    }
    if (step === 'password') {
      passwordRef.current?.focus()
    }
  }, [step])

  if (status === 'authed') return <Navigate to={from} replace />

  function goTo(next: Step) {
    setStep(next)
  }

  function handleEmailContinue(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!email.trim() || !email.includes('@')) return
    goTo('password')
  }

  async function handlePasswordSubmit(event: FormEvent<HTMLFormElement>) {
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

  const motionProps = stepMotion(reduceMotion)

  return (
    <main className="electron-no-drag relative min-h-screen w-full overflow-x-hidden bg-[#FBFBFC] font-sans text-zinc-950 antialiased">
      {/* Shared viewport anchor: logo + step stack share one top so headings stay put */}
      <div className="absolute left-1/2 top-[max(3.25rem,calc(50%-10rem))] w-full max-w-[320px] -translate-x-1/2 px-6">
        <div className="pointer-events-none flex justify-center" aria-hidden>
          <VestryLogo className="size-16" shape="rounded" />
        </div>

        <div className="relative mt-3">
          <AnimatePresence mode="wait" initial={false}>
            {step === 'methods' ? (
              <motion.div
                key="methods"
                className="flex w-full flex-col items-center"
                {...motionProps}
              >
                <h1 className="mb-6 text-center text-[20px] font-medium tracking-[-0.02em] text-zinc-900 text-balance">
                  Welcome to Vestry
                </h1>
                <PillButton onClick={() => goTo('email')}>Continue with email</PillButton>
                <p className="mt-6 text-center text-[13px] tracking-tight text-zinc-500">
                  Don&apos;t have an account?{' '}
                  <Link
                    to="/"
                    className="font-medium text-zinc-900 transition-colors hover:text-zinc-700"
                  >
                    Sign up
                  </Link>{' '}
                  or{' '}
                  <Link
                    to="/"
                    className="font-medium text-zinc-900 transition-colors hover:text-zinc-700"
                  >
                    learn more
                  </Link>
                </p>
              </motion.div>
            ) : null}

            {step === 'email' ? (
              <motion.div
                key="email"
                className="flex w-full flex-col items-center"
                {...motionProps}
              >
                <h1 className="mb-6 text-center text-[20px] font-medium tracking-[-0.02em] text-zinc-900 text-balance">
                  What&apos;s your email?
                </h1>
                <form
                  className="flex w-full flex-col items-center gap-3"
                  onSubmit={handleEmailContinue}
                >
                  <Input
                    ref={emailRef}
                    id={emailId}
                    type="email"
                    autoComplete="email"
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    className={cn(
                      'h-10 rounded-xl border-0 bg-white px-4 text-[15px] tracking-tight text-zinc-950 placeholder:text-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-900/8 focus-visible:ring-offset-0',
                      FIELD_SHADOW
                    )}
                    placeholder="Enter your email address..."
                  />
                  <PillButton type="submit" disabled={!email.trim() || !email.includes('@')}>
                    Continue with email
                  </PillButton>
                  <button
                    type="button"
                    onClick={() => goTo('methods')}
                    className="text-[13px] font-normal tracking-tight text-zinc-700 transition-colors hover:text-zinc-950 focus-visible:outline-none focus-visible:underline"
                  >
                    Back to login
                  </button>
                </form>
              </motion.div>
            ) : null}

            {step === 'password' ? (
              <motion.div
                key="password"
                className="flex w-full flex-col items-center"
                {...motionProps}
              >
                <h1 className="mb-2 text-center text-[20px] font-medium tracking-[-0.02em] text-zinc-900 text-balance">
                  Enter your password
                </h1>
                <p className="mb-6 max-w-full truncate text-center text-[13px] tracking-tight text-zinc-500">
                  {email.trim()}
                </p>
                <form
                  className="flex w-full flex-col items-center gap-3"
                  onSubmit={handlePasswordSubmit}
                >
                  <div className="relative w-full">
                    <Input
                      ref={passwordRef}
                      id={passwordId}
                      type={showPassword ? 'text' : 'password'}
                      autoComplete="current-password"
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                      disabled={submitting}
                      className={cn(
                        'h-10 rounded-xl border-0 bg-white px-4 pr-12 text-[15px] tracking-tight text-zinc-950 placeholder:text-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-900/8 focus-visible:ring-offset-0',
                        FIELD_SHADOW
                      )}
                      placeholder="Enter your password"
                    />
                    <button
                      type="button"
                      className="absolute inset-y-0 right-0 flex w-11 items-center justify-center rounded-r-xl text-zinc-400 transition-colors hover:text-zinc-700 focus-visible:text-zinc-950 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50"
                      onClick={() => setShowPassword((visible) => !visible)}
                      disabled={submitting}
                      aria-label={showPassword ? 'Hide password' : 'Show password'}
                      aria-pressed={showPassword}
                    >
                      <HugeiconsIcon
                        icon={showPassword ? ViewOffSlashIcon : ViewIcon}
                        size={18}
                        strokeWidth={1.7}
                        aria-hidden
                      />
                    </button>
                  </div>

                  {error ? (
                    <p
                      className="w-full rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-[13px] tracking-tight text-red-700"
                      role="alert"
                    >
                      {error}
                    </p>
                  ) : null}

                  <PillButton
                    type="submit"
                    disabled={submitting || password.length < 8}
                    className="bg-zinc-950 text-white shadow-[0_0_0_1px_rgba(0,0,0,0.12),0_1px_2px_-1px_rgba(0,0,0,0.12),0_2px_4px_0_rgba(0,0,0,0.08)] hover:bg-zinc-800 hover:shadow-[0_0_0_1px_rgba(0,0,0,0.16),0_1px_2px_-1px_rgba(0,0,0,0.14),0_2px_4px_0_rgba(0,0,0,0.1)]"
                  >
                    {submitting ? 'Signing in…' : 'Continue'}
                  </PillButton>
                  <button
                    type="button"
                    onClick={() => goTo('email')}
                    className="text-[13px] font-normal tracking-tight text-zinc-700 transition-colors hover:text-zinc-950 focus-visible:outline-none focus-visible:underline"
                  >
                    Back
                  </button>
                </form>
              </motion.div>
            ) : null}
          </AnimatePresence>
        </div>
      </div>
    </main>
  )
}
