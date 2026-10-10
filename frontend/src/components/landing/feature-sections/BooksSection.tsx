import type { CSSProperties } from 'react'

import { ScrollReveal } from '../motion'

export function BooksSection() {
  const booksLayoutStyle = {
    '--books-vr': 'calc((100vw / 1440 * 16 * 0.5 + 8px + 100vh / 933 * 16 * 0.5 + 8px) / 2 / 16)',
    '--books-grid-gutter-width': 'calc(20 * var(--books-vr))',
    '--books-grid-column-width': 'calc((100vw - (var(--books-grid-gutter-width) * 13)) / 12)',
    '--books-grid-unit': 'calc(var(--books-grid-column-width) + var(--books-grid-gutter-width))',
  } as CSSProperties

  return (
    <section
      id="books"
      className="landing-icomat-cover-section -mt-24 bg-background pb-20 pt-44 md:-mt-32 md:pb-28 md:pt-60"
      style={booksLayoutStyle}
    >
      <ScrollReveal className="w-full px-[var(--books-grid-gutter-width)]">
        <div className="w-full lg:w-[calc(var(--books-grid-unit)*4)]">
          <p className="text-[13px] font-semibold leading-none tracking-tight text-muted-foreground md:text-[14px]">
            Operating model
          </p>
          <h2 className="mt-5 text-[34px] font-semibold leading-[0.98] tracking-[-0.02em] text-foreground text-balance md:text-[50px] lg:text-[clamp(50px,calc(42*var(--books-vr)),60px)]">
            You shouldn't have to choose between the convenience of auto-sync and the absolute
            correctness of a manual ledger.
          </h2>
        </div>

        <div className="mt-24 flex flex-col gap-7 text-[15px] font-semibold leading-[1.2] tracking-[-0.01em] text-muted-foreground md:mt-28 md:text-[17px] lg:ml-[calc(var(--books-grid-unit)*4)] lg:mt-[calc(113*var(--books-vr))] lg:flex-row lg:gap-[var(--books-grid-unit)] lg:text-[clamp(16px,calc(15*var(--books-vr)),19px)]">
          <div className="w-full space-y-5 lg:w-[calc(var(--books-grid-unit)*3)]">
            <p className="text-strong">
              Vestry gives you the absolute control of a manual ledger, without the manual work.
            </p>
            <p>
              We provide an end-to-end solution that turns messy multi-region data into a pristine,
              self-correcting ledger.
            </p>
            <p>
              Our proprietary system combines matching algorithms, context memory, and deterministic
              validation into one controlled ledger workflow.
            </p>
            <p>
              It is tailored to your workflow. We automate the tedious parts while keeping you in
              total control.
            </p>
          </div>

          <div className="w-full space-y-5 lg:w-[calc(var(--books-grid-unit)*3-var(--books-grid-gutter-width))]">
            <p className="text-strong">For people managing wealth across multiple regions:</p>
            <div>
              <h3 className="text-foreground">Solid foundations</h3>
              <p className="mt-1">
                A broken API might delay a background sync, but it won't touch your core ledger,
                your history, or your audit trail.
              </p>
            </div>
            <div>
              <h3 className="text-foreground">All your assets in one place</h3>
              <p className="mt-1">
                Bring offshore accounts, foreign brokerages, multi-currency flows, private holdings,
                and local tax profiles into a single view.
              </p>
            </div>
            <div>
              <h3 className="text-foreground">Lower costs and zero lag</h3>
              <p className="mt-1">
                Vestry runs financial logic locally. This avoids the latency, state errors, and high
                API costs of routing raw data through external models.
              </p>
            </div>
          </div>
        </div>

        <div className="mt-24 flex flex-col gap-6 text-[15px] font-semibold leading-[1.08] tracking-[-0.01em] md:mt-28 md:text-[17px] lg:ml-[calc(var(--books-grid-unit)*4)] lg:mt-[calc(150*var(--books-vr))] lg:flex-row lg:gap-[calc(21*var(--books-vr))] lg:text-[clamp(16px,calc(17*var(--books-vr)),22px)]">
          <div className="w-full text-subtle lg:w-[calc(var(--books-grid-unit)*4)]">
            <p className="rounded-[6px] bg-muted px-6 py-4 font-mono text-[12px] font-medium uppercase leading-none tracking-[0.08em] text-muted-foreground md:text-[13px]">
              Others
            </p>
            <ul className="mt-8 divide-y divide-border/80">
              <li className="py-5">Fragmented financial records</li>
              <li className="py-5">Broken syncs</li>
              <li className="py-5">External models rebuilding state</li>
            </ul>
          </div>

          <div className="w-full text-foreground lg:w-[calc(var(--books-grid-unit)*4)]">
            <p className="rounded-[6px] bg-inverse px-6 py-4 font-mono text-[12px] font-medium uppercase leading-none tracking-[0.08em] text-inverse-foreground md:text-[13px]">
              The Vestry Way
            </p>
            <ul className="mt-8 divide-y divide-border-strong">
              <li className="py-5">User-owned ledger state</li>
              <li className="py-5">Local deterministic financial logic</li>
              <li className="py-5">Validated execution environment</li>
            </ul>
          </div>
        </div>
      </ScrollReveal>
    </section>
  )
}
