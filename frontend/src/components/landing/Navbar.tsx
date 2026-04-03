import { Link } from 'react-router-dom'

export function Navbar() {
  return (
    <nav className="fixed top-0 w-full z-50 px-8 py-5 bg-[#f5f4f0]/80 backdrop-blur-md border-b border-zinc-200/40">
      <div className="max-w-[1400px] mx-auto flex items-baseline justify-between">
        <Link to="/" className="text-[15px] tracking-tight text-zinc-900 cursor-pointer">
          Vestry
        </Link>
        <div className="hidden md:flex items-center gap-10 text-[11px] tracking-tight text-zinc-400">
          <a href="#architecture" className="hover:text-zinc-900 transition-colors duration-300">
            architecture
          </a>
          <a href="#intelligence" className="hover:text-zinc-900 transition-colors duration-300">
            intelligence
          </a>
          <a href="#roadmap" className="hover:text-zinc-900 transition-colors duration-300">
            roadmap
          </a>
        </div>
        <button className="hidden md:block text-[11px] text-zinc-900 tracking-tight border-b border-zinc-900 pb-0.5 hover:opacity-60 transition-opacity">
          request access
        </button>
      </div>
    </nav>
  )
}
