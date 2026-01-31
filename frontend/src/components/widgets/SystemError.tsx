import React from 'react'
import { Card } from '../ui/Card'
import { AlertCircle, RefreshCw, WifiOff } from 'lucide-react';
import { Button } from '../ui/Button'
import type { SystemErrorWidget } from './types'

export const SystemError: React.FC<SystemErrorWidget> = ({
  message,
  code,
  action_required,
  action_label,
  action_href,
}) => {
  return (
    <Card className="bg-white border-[#E6E6E6] p-12 flex flex-col items-center text-center max-w-2xl mx-auto shadow-sm">
      <div className="w-16 h-16 rounded-full bg-white border border-[#F0F0F0] flex items-center justify-center mb-8">
        {code === 'DATA_UNAVAILABLE' ? (
          <WifiOff className="w-6 h-6 text-black opacity-20" strokeWidth={1.5} />
        ) : (
          <AlertCircle className="w-6 h-6 text-red-600" strokeWidth={1.5} />
        )}
      </div>

      <div className="text-[10px] font-medium uppercase tracking-[0.2em] text-[#888] mb-4">
        System Protocol Failure
      </div>

      <h3 className="text-2xl text-black tracking-tight mb-6">
        {message}
      </h3>
      
      {code && (
        <div className="text-[9px] font-medium text-[#AAA] mb-10 uppercase tracking-[0.2em]">
          ERR_CODE: {code}
        </div>
      )}

      {action_label && (
        <Button 
          className="bg-black text-white hover:bg-[#222] gap-3 px-8 h-12 rounded-none font-medium text-[10px] uppercase tracking-[0.2em]"
          onClick={() => action_href && (window.location.href = action_href)}
        >
          {action_required === 'retry' && <RefreshCw className="w-3 h-3" />}
          {action_label}
        </Button>
      )}
    </Card>
  )
}
