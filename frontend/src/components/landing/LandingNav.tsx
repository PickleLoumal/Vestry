import { VestryLogo } from '@/components/brand/VestryLogo'
import { cn } from '@/lib/utils'
import { ChevronDown } from '@/components/icons/AppIcons'
import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router'
import { useLandingNavOverDark } from './use-landing-nav-over-dark'

const links = [{ to: '/articles', label: 'Article' }]

const productLinks = [{ to: '/budget', label: 'Budget' }]

function accessAnchorHref(pathname: string) {
  return pathname === '/' ? '#access' : '/#access'
}

/**
 * True once the page has scrolled past a meaningful distance — roughly the
 * first viewport — so the compact pill only appears after the hero, not on the
 * first nudge of the wheel.
 */
function useScrolled(factor = 1.4) {
  const [scrolled, setScrolled] = useState(false)
  useEffect(() => {
    const sync = () => setScrolled(window.scrollY > window.innerHeight * factor)
    sync()
    window.addEventListener('scroll', sync, { passive: true })
    window.addEventListener('resize', sync)
    return () => {
      window.removeEventListener('scroll', sync)
      window.removeEventListener('resize', sync)
    }
  }, [factor])
  return scrolled
}

function LandingBrandMark({ overDark }: { overDark: boolean }) {
  return (
    <>
      <VestryLogo
        className="size-8"
        shape="rounded"
        imageClassName={cn('transition-[filter] duration-150', overDark && 'brightness-0 invert')}
      />
      <span className="text-[15px] font-medium">Vestry</span>
    </>
  )
}

function NavActions({
  overDark,
  accessHref,
  compact = false,
}: {
  overDark: boolean
  accessHref: string
  compact?: boolean
}) {
  return (
    <div className="flex items-center gap-3">
      <a
        href={accessHref}
        className={cn(
          'relative flex items-center justify-center text-center font-normal leading-[0.65rem] tracking-normal transition-colors duration-300 focus:outline-none',
          compact ? 'rounded-full px-2.5 py-1 text-[12px]' : 'rounded-md px-3.5 py-1.5 text-[14px]',
          overDark
            ? 'bg-background text-foreground hover:bg-muted focus:bg-muted'
            : 'bg-inverse text-inverse-foreground hover:bg-inverse focus:bg-inverse'
        )}
      >
        Request access
      </a>
    </div>
  )
}

type LandingNavTheme = 'auto' | 'light' | 'dark'

export function LandingNav({ theme = 'auto' }: { theme?: LandingNavTheme }) {
  const autoOverDark = useLandingNavOverDark()
  const overDark = theme === 'auto' ? autoOverDark : theme === 'dark'
  const scrolled = useScrolled()
  const { pathname } = useLocation()
  const accessHref = accessAnchorHref(pathname)

  return (
    <>
      <LandingTopNav overDark={overDark} accessHref={accessHref} />
      <LandingPillNav overDark={overDark} visible={scrolled} accessHref={accessHref} />
    </>
  )
}

function ProductMenu({ overDark }: { overDark: boolean }) {
  return (
    <li className="group relative list-none shrink-0">
      <button
        type="button"
        className={cn(
          'inline-flex h-11 w-max cursor-pointer items-center justify-center gap-1 rounded-md px-3 text-[14px] font-normal leading-none tracking-normal transition-colors duration-150 focus:outline-none',
          overDark
            ? 'text-zinc-100 hover:text-zinc-300 focus:text-zinc-300'
            : 'text-foreground hover:text-secondary-text focus:text-secondary-text'
        )}
      >
        Product
        <ChevronDown
          className="size-3 transition-transform duration-150 group-hover:rotate-180 group-focus-within:rotate-180"
          strokeWidth={1.8}
          aria-hidden
        />
      </button>
      <div className="absolute left-0 top-full hidden pt-1 group-hover:block group-focus-within:block">
        <div
          className={cn(
            'min-w-[132px] rounded-lg p-1 shadow-[0_14px_40px_-22px_rgba(0,0,0,0.35)] backdrop-blur-[20px]',
            overDark ? 'bg-zinc-950/85 ring-1 ring-white/10' : 'bg-background/95 ring-1 ring-foreground/10'
          )}
        >
          {productLinks.map((item) => (
            <Link
              key={item.to}
              to={item.to}
              className={cn(
                'flex h-9 items-center rounded-md px-3 text-[13px] leading-none tracking-normal transition-colors focus:outline-none',
                overDark
                  ? 'text-zinc-100 hover:bg-white/10 focus:bg-white/10'
                  : 'text-foreground hover:bg-muted focus:bg-muted'
              )}
            >
              {item.label}
            </Link>
          ))}
        </div>
      </div>
    </li>
  )
}

/**
 * Floating compact pill. Always mounted so it can animate; once scrolled past
 * the hero it slides down into view (`translate-y-0`), and slides back up
 * off-screen when returning to the top — mirroring Apple's local-nav reveal
 * (`transition: transform ease-out`). `inert` keeps the hidden pill out of the
 * tab order without unmounting it.
 */
function LandingPillNav({
  overDark,
  visible,
  accessHref,
}: {
  overDark: boolean
  visible: boolean
  accessHref: string
}) {
  return (
    <div
      aria-hidden={!visible}
      inert={!visible}
      className={cn(
        'fixed inset-x-0 top-0 z-[110] px-4 py-3 transition-[transform,opacity] duration-300 ease-out md:px-6',
        visible ? 'translate-y-0 opacity-100' : 'pointer-events-none -translate-y-[150%] opacity-0'
      )}
    >
      <div className="mx-auto max-w-[1100px]">
        <div
          className={cn(
            'flex h-[54px] items-center justify-between rounded-2xl px-3 backdrop-blur-[25px] transition-colors duration-150 md:px-4',
            overDark
              ? 'bg-zinc-900/80 text-zinc-100 shadow-[0_8px_30px_-12px_rgba(0,0,0,0.6),inset_0_0_0_1px_rgba(255,255,255,0.08)]'
              : 'bg-background/85 text-foreground shadow-[0_8px_30px_-12px_rgba(0,0,0,0.18),inset_0_0_0_1px_rgba(0,0,0,0.06)]'
          )}
        >
          <Link
            to="/"
            className="inline-flex h-11 shrink-0 items-center gap-1 pl-1"
            aria-label="Vestry home"
          >
            <LandingBrandMark overDark={overDark} />
          </Link>
          <NavActions overDark={overDark} accessHref={accessHref} compact />
        </div>
      </div>
    </div>
  )
}

/**
 * Full-width top nav. Positioned `absolute` (not `fixed`) so it scrolls away
 * with the hero instead of staying pinned — matching Apple's global nav, which
 * sits at the document top and disappears as the page scrolls.
 */
function LandingTopNav({
  overDark,
  accessHref,
}: {
  overDark: boolean
  accessHref: string
}) {
  return (
    <header
      className={cn(
        'absolute inset-x-0 top-0 z-[110] h-[62px] transition-colors duration-150',
        overDark ? 'text-zinc-100' : 'text-foreground'
      )}
    >
      <div
        className={cn('absolute inset-0', overDark ? 'backdrop-blur-0' : 'backdrop-blur-[25px]')}
      />
      <nav className="absolute inset-0 flex h-[62px] w-full flex-col justify-between bg-transparent px-6 transition-colors duration-150 md:px-8">
        <div className="relative flex size-full items-center transition-colors duration-150">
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
                <ProductMenu overDark={overDark} />
                {links.map((l) => (
                  <li key={l.to} className="list-none shrink-0">
                    <Link
                      to={l.to}
                      className={cn(
                        'inline-flex h-11 w-max cursor-pointer items-center justify-center rounded-md px-3 text-[14px] font-normal leading-none tracking-normal transition-colors duration-150 focus:outline-none',
                        overDark
                          ? 'text-zinc-100 hover:text-zinc-300 focus:text-zinc-300'
                          : 'text-foreground hover:text-secondary-text focus:text-secondary-text'
                      )}
                    >
                      {l.label}
                    </Link>
                  </li>
                ))}
              </ul>
            </div>

            <NavActions overDark={overDark} accessHref={accessHref} />
          </div>

          <div className="flex w-full items-center justify-between gap-4 lg:hidden">
            <Link to="/" className="inline-flex h-11 items-center" aria-label="Vestry home">
              <LandingBrandMark overDark={overDark} />
            </Link>
            <a
              href={accessHref}
              className={cn(
                'relative flex h-[34px] items-center justify-center rounded-md px-4 text-center text-[14px] font-normal leading-none tracking-normal transition-colors duration-300 focus:outline-none',
                overDark
                  ? 'bg-background text-foreground hover:bg-muted focus:bg-muted'
                  : 'bg-inverse text-inverse-foreground hover:bg-inverse focus:bg-inverse'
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
