import React, { useState } from 'react'
import { AlertTriangle, X } from 'lucide-react';
import type { WarningBannerWidget } from './types'

export const WarningBanner: React.FC<WarningBannerWidget> = ({
  message,
  dismissible = true,
}) => {
  const [visible, setVisible] = useState(true)

  if (!visible) return null

  return (
    <div className="bg-[#FFFDF5] border border-[#E6E6E6] p-4 flex items-center gap-4 animate-slide-up shadow-sm">
      <div className="shrink-0">
        <AlertTriangle className="w-4 h-4 text-amber-600" strokeWidth={1.5} />
      </div>
      
      <div className="flex-1 text-[11px] font-medium uppercase tracking-[0.2em] text-black/60 leading-relaxed">
        {message}
      </div>
      
      {dismissible && (
        <button 
          onClick={() => setVisible(false)}
          className="shrink-0 w-8 h-8 flex items-center justify-center text-black/20 hover:text-black transition-colors"
        >
          <X className="w-4 h-4" />
        </button>
      )}
    </div>
  )
}
