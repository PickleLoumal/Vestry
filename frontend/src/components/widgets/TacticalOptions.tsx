import React from 'react'
import { ArrowRight } from 'lucide-react';
import { cn } from '../../lib/utils'
import type { TacticalOptionsWidget } from './types'
import { CitationText } from './CitationText'

export const TacticalOptions: React.FC<TacticalOptionsWidget> = ({
  title,
  options,
  show_risk_badge = true,
}) => {
  return (
    <div className="w-full">
      {title && (
        <div className="text-[11px] font-medium text-zinc-500 mb-4">
          {title}
        </div>
      )}
      
      <div className="divide-y divide-[#F0F0F0]">
        {(options as any[]).map((option: any, i: number) => (
          <div 
            key={i} 
            className="group flex gap-6 py-5 items-start cursor-pointer transition-colors first:pt-0 last:pb-0"
          >
            {/* Index Number: Swiss Terminal Style 01. */}
            <div className="text-[10px] font-medium text-[#CCC] pt-1 w-8 shrink-0 group-hover:text-black transition-colors">
              {String(i + 1).padStart(2, '0')}.
            </div>
            
            <div className="flex-1 space-y-1">
              <div className="flex items-center gap-3">
                {/* Tactical Content - Main Focal Point with Citation Support */}
                <p className="text-[15px] font-normal text-black leading-relaxed max-w-2xl">
                  <CitationText>{String(option.description || '')}</CitationText>
                </p>
                
                {show_risk_badge && option.risk_level && (
                  <span className={cn(
                    "text-[10px] font-medium px-1.5 py-0.5 rounded-sm self-start",
                    String(option.risk_level).toLowerCase() === 'high' ? "text-red-600 bg-red-50" :
                    String(option.risk_level).toLowerCase() === 'medium' ? "text-amber-600 bg-amber-50" :
                    "text-emerald-600 bg-emerald-50"
                  )}>
                    {String(option.risk_level)}
                  </span>
                )}
              </div>

              {/* Title as sub-metadata if it's meaningful, otherwise low-key */}
              <h4 className="text-[11px] font-medium text-zinc-500">
                {String(option.title || '')}
              </h4>
            </div>

            {/* Action Arrow (Visible on Hover) */}
            {option.action && (
              <div className="pt-1 opacity-0 group-hover:opacity-100 transition-all duration-300 transform translate-x-[-10px] group-hover:translate-x-0">
                <ArrowRight className="w-4 h-4 text-black" strokeWidth={1} />
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
