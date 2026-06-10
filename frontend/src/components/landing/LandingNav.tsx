import { Link } from 'react-router-dom'

const links = [
  { href: '#books', label: 'Your books' },
  { href: '#team', label: 'The team' },
  { href: '#plans', label: 'Plans' },
  { href: '#ledger', label: 'The ledger' },
  { href: '#faq', label: 'FAQ' },
]

export function LandingNav() {
  return (
    <nav className="fixed top-0 w-full z-50 px-6 md:px-12 py-3.5 bg-white/85 backdrop-blur-md border-b border-zinc-200/60">
      <div className="max-w-[1200px] mx-auto flex items-center justify-between">
        <Link to="/" className="text-[16px] font-medium tracking-tight text-zinc-900">
          Vestry
        </Link>
        <div className="hidden md:flex items-center gap-8 text-[13px] tracking-tight text-zinc-500">
          {links.map((l) => (
            <a
              key={l.href}
              href={l.href}
              className="hover:text-zinc-900 transition-colors duration-200"
            >
              {l.label}
            </a>
          ))}
        </div>
        <a
          href="#access"
          className="text-[13px] tracking-tight text-white bg-zinc-950 px-4 py-2 rounded-lg hover:bg-zinc-800 transition-colors duration-200"
        >
          Request access
        </a>
      </div>
    </nav>
  )
}
