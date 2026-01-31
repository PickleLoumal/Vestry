import React, { useState, useEffect } from 'react'
import { WidgetRenderer } from './WidgetRenderer'
import { ChevronDown, ChevronRight } from 'lucide-react';
import { cn } from '../../lib/utils'
import type { Section, SectionLayout, AnyWidget } from './types'

// Type guard to check if an item is a Section
const isSection = (item: Section | AnyWidget): item is Section => {
  return 'widgets' in item && Array.isArray((item as Section).widgets)
}

export const SectionRenderer: React.FC<{ section: Section; delay?: number }> = ({ section, delay = 0 }) => {
  const [isCollapsed, setIsCollapsed] = useState(section.collapsed || false)
  const [isVisible, setIsVisible] = useState(false)

  useEffect(() => {
    const timeout = setTimeout(() => setIsVisible(true), delay)
    return () => clearTimeout(timeout)
  }, [delay])

  // Layout classes - Integrated Style: tight gaps, no boxes
  const layoutClasses = {
    row: "flex flex-col md:flex-row gap-x-12 gap-y-6",
    column: "flex flex-col gap-6",
    grid: "grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6",
    full: "w-full",
    tabs: "flex flex-col gap-6", 
  }

  // Handle grid columns override
  const gridStyle = section.layout === 'grid' && section.columns 
    ? { gridTemplateColumns: `repeat(${section.columns}, minmax(0, 1fr))` } 
    : undefined

  if (!isVisible) return null

  return (
    <div className="w-full mb-8 last:mb-0 animate-in fade-in slide-in-from-bottom-2 duration-300">
      {/* Section Header - Subtle label instead of heavy line */}
      {section.title && (
        <div 
          className={cn(
            "flex items-center gap-2 mb-4",
            section.collapsed !== undefined ? "cursor-pointer select-none group" : ""
          )}
          onClick={() => section.collapsed !== undefined && setIsCollapsed(!isCollapsed)}
        >
          {section.collapsed !== undefined && (
            <div className="text-[#CCC] group-hover:text-black transition-colors">
              {isCollapsed ? <ChevronRight className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
            </div>
          )}
          <span className="text-[10px] font-medium uppercase tracking-[0.2em] text-[#999]">
            {section.title}
          </span>
        </div>
      )}

      {/* Section Content */}
      {!isCollapsed && (
        <div 
          className={layoutClasses[section.layout || 'column']}
          style={gridStyle}
        >
          {(section.widgets || []).map((item, index) => (
            <div 
              key={item.id || index} 
              className={cn(
                // For row layout, allow items to grow but keep them lean
                section.layout === 'row' ? "shrink-0" : "w-full",
                "animate-in fade-in duration-300"
              )}
              style={{ animationDelay: `${index * 50}ms` }}
            >
              {isSection(item) ? (
                <SectionRenderer section={item} delay={index * 100} />
              ) : (
                <WidgetRenderer widget={item} />
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export const LayoutRenderer: React.FC<{ layout: SectionLayout }> = ({ layout }) => {
  return (
    <div className="flex flex-col gap-6 w-full">
      {(layout.sections || []).map((section, index) => (
        <SectionRenderer key={section.id} section={section} delay={index * 150} />
      ))}
    </div>
  )
}
