export function Footer() {
  return (
    <footer className="py-24 border-t border-brown-900/5 text-center bg-paper-light/50">
      <div className="text-3xl font-serif font-medium tracking-tight text-brown-900 mb-8">Vestry.</div>
      <div className="flex justify-center gap-10 text-[11px] font-mono uppercase tracking-widest text-brown-900/40 mb-12">
        <a href="#" className="hover:text-brown-900 transition-colors">Twitter</a>
        <a href="#" className="hover:text-brown-900 transition-colors">LinkedIn</a>
        <a href="#" className="hover:text-brown-900 transition-colors">Manifesto</a>
      </div>
      <p className="text-[10px] text-brown-900/20 font-mono">© 2025 Vestry Financial Labs. San Francisco.</p>
    </footer>
  )
}

