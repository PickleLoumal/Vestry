import { Button, Spinner } from '../ui'

export interface OperationsBarProps {
  shockIncome: number
  shockExpense: number
  onShockIncomeChange: (value: number) => void
  onShockExpenseChange: (value: number) => void
  onHealthCheck: () => void
  onDeepScan: () => void
  isScanning: boolean
}

export function OperationsBar({
  shockIncome,
  shockExpense,
  onShockIncomeChange,
  onShockExpenseChange,
  onHealthCheck,
  onDeepScan,
  isScanning,
}: OperationsBarProps) {
  return (
    <div className="vestry-card rounded-sm p-4 mb-8 flex flex-col md:flex-row items-center justify-between gap-6">
      <div className="flex items-center gap-6 w-full md:w-auto">
        <div className="flex gap-4 items-center text-xs">
          <div className="bg-white/40 border border-brown-900/10 px-3 py-1.5 rounded-sm flex items-center gap-2">
            <span className="text-[9px] uppercase tracking-widest text-brown-900/40">
              Income Drop
            </span>
            <div className="flex items-baseline">
              <input
                type="number"
                value={shockIncome}
                onChange={(e) => onShockIncomeChange(Number(e.target.value))}
                className="bg-transparent w-8 text-brown-900 font-mono font-bold outline-none text-right"
                min="0"
                max="100"
              />
              <span className="text-brown-900/40 font-mono ml-0.5">%</span>
            </div>
          </div>
          <div className="bg-white/40 border border-brown-900/10 px-3 py-1.5 rounded-sm flex items-center gap-2">
            <span className="text-[9px] uppercase tracking-widest text-brown-900/40">
              Exp. Increase
            </span>
            <div className="flex items-baseline">
              <input
                type="number"
                value={shockExpense}
                onChange={(e) => onShockExpenseChange(Number(e.target.value))}
                className="bg-transparent w-8 text-red-800 font-mono font-bold outline-none text-right"
                min="0"
                max="100"
              />
              <span className="text-brown-900/40 font-mono ml-0.5">%</span>
            </div>
          </div>
        </div>
      </div>

      <div className="flex items-center gap-4 w-full md:w-auto">
        <Button
          type="button"
          variant="ghost"
          onClick={onHealthCheck}
          className="h-auto rounded-none px-0 py-0.5 text-[10px] font-mono uppercase tracking-widest text-brown-900/60 hover:bg-transparent hover:text-brown-900"
        >
          Run Diagnostic
        </Button>
        <Button
          type="button"
          onClick={onDeepScan}
          disabled={isScanning}
          aria-busy={isScanning}
          className="px-8 py-3 text-xs"
        >
          {isScanning ? (
            <>
              <Spinner data-icon="inline-start" className="text-primary-foreground" />
              Scanning...
            </>
          ) : (
            'Initiate Deep Scan'
          )}
        </Button>
      </div>
    </div>
  )
}
