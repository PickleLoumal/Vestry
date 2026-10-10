import { VestryLogo } from '@/components/brand/VestryLogo'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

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
    <div className="min-h-screen bg-surface-soft font-sans text-foreground">
      <header className="border-b border-border/80 bg-background">
        <nav className="mx-auto flex h-16 w-full max-w-5xl items-center justify-between px-6 lg:px-8">
          <Link
            to="/"
            className="inline-flex items-center gap-2 text-sm font-medium"
            aria-label="Vestry home"
          >
            <VestryLogo className="size-8" shape="rounded" />
            <span>Vestry</span>
          </Link>
          <Link className="text-sm text-muted-foreground transition-colors hover:text-foreground" to="/">
            Back to website
          </Link>
        </nav>
      </header>

      <main className="mx-auto w-full max-w-3xl px-6 py-16 lg:px-8 lg:py-24">
        <header className="border-b border-border pb-10">
          <p className="text-xs font-medium uppercase tracking-[0.16em] text-muted-foreground">
            Legal
          </p>
          <h1 className="mt-4 text-4xl font-medium tracking-[-0.04em] text-foreground sm:text-5xl">
            {title}
          </h1>
          <p className="mt-5 max-w-2xl text-base leading-7 text-secondary-text">{description}</p>
          <p className="mt-4 text-sm text-subtle">Last updated {updatedAt}</p>
        </header>

        <article className="legal-document mt-12 space-y-10 text-[15px] leading-7 text-secondary-text">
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
      <h2 className="text-xl font-medium tracking-[-0.025em] text-foreground">{title}</h2>
      <div className="mt-4 space-y-4">{children}</div>
    </section>
  )
}
