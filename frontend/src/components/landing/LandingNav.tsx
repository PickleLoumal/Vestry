import { VestryLogo } from '@/components/brand/VestryLogo'
import { Link } from 'react-router-dom'

const links = [
  { href: '#books', label: 'Books' },
  { href: '#budget', label: 'Budget' },
  { href: '#citation', label: 'Citation' },
  { href: '#memory', label: 'Memory' },
  { href: '#goals', label: 'Goals' },
  { href: '#ledger', label: 'Ledger' },
]

export function LandingNav() {
  return (
    <header className="fixed inset-x-0 top-0 z-50 h-[62px] text-zinc-950">
      <div className="absolute inset-0 backdrop-blur-[25px]" />
      <nav className="fixed top-0 flex h-[62px] w-full flex-col justify-between border-b border-transparent bg-transparent px-6 md:px-12">
        <div className="relative mx-auto flex size-full max-w-[1200px] items-center transition-colors duration-150">
          <div className="hidden w-full items-center justify-between lg:flex">
            <div className="flex min-w-0 items-center gap-4">
              <Link
                to="/"
                className="inline-flex h-11 shrink-0 items-center justify-center"
                aria-label="Vestry home"
              >
                <VestryLogo className="size-8" />
              </Link>

              <ul className="flex list-none items-center justify-start p-0">
                {links.map((l) => (
                  <li key={l.href} className="list-none shrink-0">
                    <a
                      href={l.href}
                      className="inline-flex h-11 w-max cursor-pointer items-center justify-center rounded-md px-3 text-[14px] font-normal leading-none tracking-normal text-zinc-950 transition-colors duration-150 hover:text-zinc-600 focus:text-zinc-600 focus:outline-none"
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
                className="block rounded-md bg-white/[0.05] px-4 py-3 text-center text-[14px] font-normal leading-[0.65rem] tracking-normal text-zinc-950 shadow-[inset_0_0_2px_rgba(255,255,255,0.6)] transition-colors duration-150 hover:bg-zinc-950 hover:text-white focus:bg-zinc-950 focus:text-white focus:outline-none"
              >
                Sign in
              </Link>
              <a
                href="#access"
                className="relative flex items-center justify-center rounded-md bg-zinc-950 px-4 py-3 text-center text-[14px] font-normal leading-[0.65rem] tracking-normal text-white transition-colors duration-300 hover:bg-zinc-800 focus:bg-zinc-800 focus:outline-none"
              >
                Request access
              </a>
            </div>
          </div>

          <div className="flex w-full items-center justify-between gap-4 lg:hidden">
            <Link
              to="/"
              className="inline-flex h-11 items-center justify-center"
              aria-label="Vestry home"
            >
              <VestryLogo className="size-8" />
            </Link>
            <a
              href="#access"
              className="relative flex h-[34px] items-center justify-center rounded-md bg-zinc-950 px-4 text-center text-[14px] font-normal leading-none tracking-normal text-white transition-colors duration-300 hover:bg-zinc-800 focus:bg-zinc-800 focus:outline-none"
            >
              Request access
            </a>
          </div>
        </div>
      </nav>
    </header>
  )
}
