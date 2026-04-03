import type { ReactNode } from 'react'
import { cn } from '../../lib/utils'

export interface FeatureCardProps {
  title: string
  subtitle: string
  children: ReactNode
  className?: string
}

export function FeatureCard({ title, subtitle, children, className = '' }: FeatureCardProps) {
  return (
    <div
      className={cn(
        'p-10 md:p-12 rounded-xl border border-white/20 bg-paper-light/40 shadow-lg shadow-brown-900/5',
        'relative overflow-hidden transition-all duration-700',
        'hover:bg-paper-light/60 hover:shadow-2xl hover:shadow-brown-900/10 hover:-translate-y-1',
        className
      )}
    >
      <div className="relative z-10 h-full flex flex-col">
        <h3 className="text-3xl font-sans text-brown-900 mb-4 tracking-tight">{title}</h3>
        <p className="text-base text-brown-900/60 leading-relaxed mb-12 font-sans max-w-sm">
          {subtitle}
        </p>
        <div className="mt-auto w-full">{children}</div>
      </div>
    </div>
  )
}
