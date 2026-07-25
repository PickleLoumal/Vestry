import { VestryLogo } from '@/components/brand/VestryLogo'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

export function LegalPageShell({
  title,
  description,
  updatedAt,
  children,
}: {
  title: string
  description: string
  updatedAt: string
  children: ReactNode
}) {
  return (
    <div className="min-h-screen bg-[#fcfcfc] font-sans text-zinc-900">
      <header className="border-b border-zinc-200/80 bg-white">
        <nav className="mx-auto flex h-16 w-full max-w-5xl items-center justify-between px-6 lg:px-8">
          <Link
            to="/"
            className="inline-flex items-center gap-2 text-sm font-medium"
            aria-label="Vestry home"
          >
            <VestryLogo className="size-8" shape="rounded" />
            <span>Vestry</span>
          </Link>
          <Link className="text-sm text-zinc-500 transition-colors hover:text-zinc-900" to="/">
            Back to website
          </Link>
        </nav>
      </header>

      <main className="mx-auto w-full max-w-3xl px-6 py-16 lg:px-8 lg:py-24">
        <header className="border-b border-zinc-200 pb-10">
          <p className="text-xs font-medium uppercase tracking-[0.16em] text-zinc-500">
            Legal
          </p>
          <h1 className="mt-4 text-4xl font-medium tracking-[-0.04em] text-zinc-950 sm:text-5xl">
            {title}
          </h1>
          <p className="mt-5 max-w-2xl text-base leading-7 text-zinc-600">{description}</p>
          <p className="mt-4 text-sm text-zinc-400">Last updated {updatedAt}</p>
        </header>

        <article className="legal-document mt-12 space-y-10 text-[15px] leading-7 text-zinc-600">
          {children}
        </article>
      </main>
    </div>
  )
}

export function LegalSection({
  title,
  children,
}: {
  title: string
  children: ReactNode
}) {
  return (
    <section>
      <h2 className="text-xl font-medium tracking-[-0.025em] text-zinc-950">{title}</h2>
      <div className="mt-4 space-y-4">{children}</div>
    </section>
  )
}
