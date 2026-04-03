export interface HeaderProps {
  isConnected: boolean
  transactionCount: number | null
}

export function Header({ isConnected, transactionCount }: HeaderProps) {
  return (
    <header className="flex justify-between items-end mb-12 border-b border-brown-900/10 pb-6 max-w-[90%] 2xl:max-w-[1800px] mx-auto">
      <div>
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-brown-900/10 bg-white/30 text-[10px] font-mono uppercase tracking-widest text-brown-800 mb-4">
          <span className="w-1.5 h-1.5 rounded-full bg-brown-600"></span>
          System Operational
        </div>
        <h1 className="text-5xl font-sans font-medium tracking-tight text-brown-900 mb-2">
          Vestry.{' '}
          <span className="text-brown-400 font-light text-3xl align-middle">Quant Engine</span>
        </h1>
        <p className="text-brown-800/60 text-sm font-sans tracking-wide">
          Digital Sovereign Wealth Infrastructure
        </p>
      </div>
      <div className="text-right font-mono">
        <div
          className={`text-[10px] uppercase tracking-widest mb-1 flex items-center justify-end gap-2 ${
            isConnected ? 'text-green-700' : 'text-red-700/70'
          }`}
        >
          <span
            className={`w-2 h-2 rounded-full ${
              isConnected ? 'bg-green-600' : 'bg-red-500 animate-pulse'
            }`}
          ></span>
          {isConnected ? 'Connected' : 'Disconnected'}
        </div>
        <div className="text-[10px] text-brown-900/40">
          SYS.VER.0.3.1 // TXS: {transactionCount ?? '--'}
        </div>
      </div>
    </header>
  )
}
