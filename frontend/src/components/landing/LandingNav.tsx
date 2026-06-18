import { VestryLogo } from '@/components/brand/VestryLogo'
import { cn } from '@/lib/utils'
import { Link } from 'react-router-dom'
import { useLandingNavOverDark } from './use-landing-nav-over-dark'

const links = [
  { href: '#books', label: 'Books' },
  { href: '#budget', label: 'Budget' },
  { href: '#citation', label: 'Citation' },
  { href: '#memory', label: 'Memory' },
  { href: '#goals', label: 'Goals' },
  { href: '#ledger', label: 'Ledger' },
]

function LandingBrandMark({ overDark }: { overDark: boolean }) {
  return (
    <>
      <VestryLogo
        className="size-8"
        imageClassName={cn(
          'transition-[filter] duration-150',
          overDark && 'brightness-0 invert'
        )}
      />
      <span className="text-[15px] font-medium tracking-[-0.02em]">Vestry</span>
    </>
  )
}

export function LandingNav() {
  const overDark = useLandingNavOverDark()

  return (
    <header
      className={cn(
        'fixed inset-x-0 top-0 z-50 h-[62px] transition-colors duration-150',
        overDark ? 'text-zinc-100' : 'text-zinc-950'
      )}
    >
      <div className="absolute inset-0 backdrop-blur-[25px]" />
      <nav
        className={cn(
          'fixed top-0 flex h-[62px] w-full flex-col justify-between px-6 md:px-12 transition-colors duration-150',
          overDark ? 'bg-zinc-950/20' : 'bg-transparent'
        )}
      >
        <div className="relative mx-auto flex size-full max-w-[1200px] items-center transition-colors duration-150">
          <div className="hidden w-full items-center justify-between lg:flex">
            <div className="flex min-w-0 items-center gap-4">
              <Link
                to="/"
                className="inline-flex h-11 shrink-0 items-center"
                aria-label="Vestry home"
              >
                <LandingBrandMark overDark={overDark} />
              </Link>

              <ul className="flex list-none items-center justify-start p-0">
                {links.map((l) => (
                  <li key={l.href} className="list-none shrink-0">
                    <a
                      href={l.href}
                      className={cn(
                        'inline-flex h-11 w-max cursor-pointer items-center justify-center rounded-md px-3 text-[14px] font-normal leading-none tracking-normal transition-colors duration-150 focus:outline-none',
                        overDark
                          ? 'text-zinc-100 hover:text-zinc-300 focus:text-zinc-300'
                          : 'text-zinc-950 hover:text-zinc-600 focus:text-zinc-600'
                      )}
                    >
                      {l.label}
                    </a>
                  </li>
                ))}
              </ul>
            </div>

            <div className="flex items-center gap-4">
              <Link
                to="/login"
                className={cn(
                  'block rounded-md px-4 py-3 text-center text-[14px] font-normal leading-[0.65rem] tracking-normal transition-colors duration-150 focus:outline-none',
                  overDark
                    ? 'border border-white/25 bg-white/10 text-zinc-100 hover:bg-white hover:text-zinc-950 focus:bg-white focus:text-zinc-950'
                    : 'bg-white/[0.05] text-zinc-950 shadow-[inset_0_0_2px_rgba(255,255,255,0.6)] hover:bg-zinc-950 hover:text-white focus:bg-zinc-950 focus:text-white'
                )}
              >
                Sign in
              </Link>
              <a
                href="#access"
                className={cn(
                  'relative flex items-center justify-center rounded-md px-4 py-3 text-center text-[14px] font-normal leading-[0.65rem] tracking-normal transition-colors duration-300 focus:outline-none',
                  overDark
                    ? 'bg-white text-zinc-950 hover:bg-zinc-100 focus:bg-zinc-100'
                    : 'bg-zinc-950 text-white hover:bg-zinc-800 focus:bg-zinc-800'
                )}
              >
                Request access
              </a>
            </div>
          </div>

          <div className="flex w-full items-center justify-between gap-4 lg:hidden">
            <Link
              to="/"
              className="inline-flex h-11 items-center"
              aria-label="Vestry home"
            >
              <LandingBrandMark overDark={overDark} />
            </Link>
            <a
              href="#access"
              className={cn(
                'relative flex h-[34px] items-center justify-center rounded-md px-4 text-center text-[14px] font-normal leading-none tracking-normal transition-colors duration-300 focus:outline-none',
                overDark
                  ? 'bg-white text-zinc-950 hover:bg-zinc-100 focus:bg-zinc-100'
                  : 'bg-zinc-950 text-white hover:bg-zinc-800 focus:bg-zinc-800'
              )}
            >
              Request access
            </a>
          </div>
        </div>
      </nav>
    </header>
  )
}
