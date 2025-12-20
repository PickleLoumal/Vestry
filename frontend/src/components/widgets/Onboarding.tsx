import React from 'react'
import { Card } from '../ui/Card'
import { Button } from '../ui/Button'
import { CheckCircle2, Circle, ArrowRight } from 'lucide-react'
import { cn } from '../../lib/utils'
import type { OnboardingWidget } from './types'

export const Onboarding: React.FC<OnboardingWidget> = ({
  steps,
  current_step,
  cta_label,
  cta_href,
}) => {
  return (
    <div className="max-w-2xl mx-auto py-8">
      <div className="mb-12">
        <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-[#888] mb-4">
          SYSTEM INITIALIZATION
        </div>
        <h2 className="text-3xl font-serif text-black tracking-tight mb-4">
          Welcome to Vestry
        </h2>
        <p className="text-[#666] font-sans font-light leading-relaxed max-w-md">
          Let's set up your digital family office. Complete these steps to activate your personal CFO.
        </p>
      </div>

      <Card className="p-8">
        <div className="space-y-8">
          {steps.map((step, index) => {
            const currentStepIndex = current_step ?? 0
            const isCompleted = index < currentStepIndex
            const isCurrent = index === currentStepIndex
            
            return (
              <div 
                key={index}
                className={cn(
                  "relative flex gap-6 transition-opacity duration-500",
                  !isCurrent && !isCompleted && "opacity-30"
                )}
              >
                {/* Connector Line */}
                {index !== steps.length - 1 && (
                  <div className={cn(
                    "absolute left-[9px] top-8 bottom-[-32px] w-px",
                    isCompleted ? "bg-emerald-500/20" : "bg-[#E6E6E6]"
                  )} />
                )}

                <div className="shrink-0 pt-1">
                  {isCompleted ? (
                    <CheckCircle2 className="w-5 h-5 text-emerald-600" strokeWidth={1.5} />
                  ) : isCurrent ? (
                    <div className="w-5 h-5 rounded-full border border-black flex items-center justify-center">
                      <div className="w-2.5 h-2.5 rounded-full bg-black" />
                    </div>
                  ) : (
                    <Circle className="w-5 h-5 text-[#E6E6E6]" strokeWidth={1.5} />
                  )}
                </div>

                <div className="pb-2">
                  <h4 className={cn(
                    "text-sm font-medium mb-1 tracking-wide",
                    isCurrent ? "text-black" : "text-[#888]"
                  )}>
                    {step.title}
                  </h4>
                  <p className="text-xs text-[#666] font-light leading-relaxed">
                    {step.description}
                  </p>
                </div>
              </div>
            )
          })}
        </div>

        {cta_label && (
          <div className="mt-12 pt-8 border-t border-[#E6E6E6] flex justify-end">
            <Button 
              className="bg-black text-white hover:bg-[#222] gap-3 pl-6 pr-4 h-12 rounded-none"
              onClick={() => cta_href && (window.location.href = cta_href)}
            >
              {cta_label}
              <ArrowRight className="w-4 h-4 opacity-60" />
            </Button>
          </div>
        )}
      </Card>
    </div>
  )
}
