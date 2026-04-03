import { Button, Card, Spinner } from '../ui'

export interface OperationsPanelProps {
  shockIncome: number
  shockExpense: number
  onShockIncomeChange: (value: number) => void
  onShockExpenseChange: (value: number) => void
  onHealthCheck: () => void
  onDeepScan: () => void
  isScanning: boolean
}

export function OperationsPanel({
  shockIncome,
  shockExpense,
  onShockIncomeChange,
  onShockExpenseChange,
  onHealthCheck,
  onDeepScan,
  isScanning,
}: OperationsPanelProps) {
  return (
    <Card className="p-8">
      <h2 className="text-2xl font-sans text-brown-900 mb-6 italic">Operations</h2>

      <div className="space-y-5">
        <Button variant="outline" onClick={onHealthCheck}>
          Run System Diagnostic
        </Button>

        <div className="h-px bg-brown-900/10 w-full"></div>

        <div className="space-y-3">
          <label className="text-[10px] uppercase tracking-widest text-brown-900/40">
            Simulation Parameters
          </label>
          <div className="flex gap-3 text-xs">
            <div className="flex-1 bg-white/40 border border-brown-900/10 p-3 rounded-sm">
              <span className="block text-brown-900/40 mb-1 text-[9px] uppercase">Income Drop</span>
              <div className="flex items-baseline">
                <input
                  type="number"
                  value={shockIncome}
                  onChange={(e) => onShockIncomeChange(Number(e.target.value))}
                  className="bg-transparent w-full text-brown-900 font-mono font-bold outline-none text-lg"
                  min="0"
                  max="100"
                />
                <span className="text-brown-900/40 font-mono">%</span>
              </div>
            </div>
            <div className="flex-1 bg-white/40 border border-brown-900/10 p-3 rounded-sm">
              <span className="block text-brown-900/40 mb-1 text-[9px] uppercase">
                Exp. Increase
              </span>
              <div className="flex items-baseline">
                <input
                  type="number"
                  value={shockExpense}
                  onChange={(e) => onShockExpenseChange(Number(e.target.value))}
                  className="bg-transparent w-full text-red-800 font-mono font-bold outline-none text-lg"
                  min="0"
                  max="100"
                />
                <span className="text-brown-900/40 font-mono">%</span>
              </div>
            </div>
          </div>
        </div>

        <Button type="button" onClick={onDeepScan} disabled={isScanning} aria-busy={isScanning}>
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
    </Card>
  )
}
