import { useEffect, useRef } from 'react'
import { cn } from '../../lib/utils'
import type { LogEntry } from '@/shared/api/types'

export interface ConsoleProps {
  logs: LogEntry[]
}

export function Console({ logs }: ConsoleProps) {
  const containerRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (containerRef.current) {
      containerRef.current.scrollTop = containerRef.current.scrollHeight
    }
  }, [logs])

  const getLogStyles = (type: LogEntry['type']) => {
    switch (type) {
      case 'error':
        return 'text-red-700 font-bold border-red-300'
      case 'success':
        return 'text-green-700 font-medium'
      case 'process':
        return 'text-brown-600 loading-cursor border-brown-400'
      default:
        return 'text-brown-900/70'
    }
  }

  const formatLog = (log: LogEntry) => {
    if (log.type === 'process') {
      return `> ${log.message}`
    }
    if (log.type === 'error') {
      return `[${log.timestamp}] ERROR: ${log.message}`
    }
    if (log.timestamp) {
      return `[${log.timestamp}] ${log.message}`
    }
    return log.message
  }

  // Modified to remove card styling since it's now embedded
  return (
    <div className="h-full flex flex-col font-mono text-xs bg-[#FDFBF7]">
      <div 
        ref={containerRef}
        className="flex-1 overflow-y-auto p-4 space-y-2"
      >
        {logs.map((log) => (
          <div
            key={log.id}
            className={cn(
              'border-l-2 border-transparent pl-2 py-0.5',
              getLogStyles(log.type)
            )}
          >
            {formatLog(log)}
          </div>
        ))}
      </div>
    </div>
  )
}
