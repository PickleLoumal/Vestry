import { Link } from 'react-router-dom'

export function Navbar() {
  return (
    <nav className="fixed top-0 w-full z-50 px-8 py-6 bg-paper/80 backdrop-blur-md border-b border-brown-900/5">
      <div className="max-w-[1400px] mx-auto flex items-baseline justify-between">
        <Link to="/" className="text-3xl font-serif font-medium tracking-tight text-brown-900 cursor-pointer">
          Vestry.
        </Link>
        <div className="hidden md:flex items-center gap-10 text-[11px] font-mono uppercase tracking-widest text-brown-900/50">
          <a href="#paradox" className="hover:text-brown-900 transition-colors">Analysis</a>
          <a href="#solution" className="hover:text-brown-900 transition-colors">Intelligence</a>
          <a href="#roadmap" className="hover:text-brown-900 transition-colors">Plan</a>
          <a href="#pricing" className="hover:text-brown-900 transition-colors">Membership</a>
          <Link to="/quant" className="hover:text-brown-900 transition-colors">Quant Engine</Link>
        </div>
        <button className="hidden md:block text-xs font-mono border-b border-brown-900 text-brown-900 pb-0.5 hover:opacity-60 transition-opacity">
          MEMBER LOGIN
        </button>
      </div>
    </nav>
  )
}

