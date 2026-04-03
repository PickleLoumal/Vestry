import type { LogEntry, LogType } from '@/shared/api/types'
import { useCallback, useState } from 'react'

export function useConsole() {
  const [logs, setLogs] = useState<LogEntry[]>([
    {
      id: 'init',
      message: '// Ready for instructions...',
      type: 'info',
      timestamp: '',
    },
  ])

  const log = useCallback((message: string, type: LogType = 'info') => {
    const timestamp = new Date().toISOString().split('T')[1].split('.')[0]
    const id = `${Date.now()}-${Math.random().toString(36).substr(2, 9)}`

    setLogs((prev) => {
      // If this is a process log, remove the loading state from previous process
      if (type === 'process') {
        return [
          ...prev.map((l) => (l.type === 'process' ? { ...l, type: 'info' as LogType } : l)),
          { id, message, type, timestamp },
        ]
      }
      return [...prev, { id, message, type, timestamp }]
    })
  }, [])

  const clearProcessing = useCallback(() => {
    setLogs((prev) =>
      prev.map((l) => (l.type === 'process' ? { ...l, type: 'info' as LogType } : l))
    )
  }, [])

  const clear = useCallback(() => {
    setLogs([
      {
        id: 'init',
        message: '// Ready for instructions...',
        type: 'info',
        timestamp: '',
      },
    ])
  }, [])

  return { logs, log, clearProcessing, clear }
}
