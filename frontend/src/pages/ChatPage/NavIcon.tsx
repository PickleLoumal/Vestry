import type { LucideIcon } from 'lucide-react';

interface NavIconProps {
  icon: LucideIcon;
  active?: boolean;
  label?: string;
  expanded?: boolean;
}

export const NavIcon = ({ icon: Icon, active, label, expanded }: NavIconProps) => (
  <div className={`
    cursor-pointer transition-all duration-300 group relative flex items-center gap-3 rounded-xl
    ${expanded ? 'px-4 py-2.5' : 'p-3 justify-center'}
    ${active 
      ? 'text-[#28374A] bg-[#28374A]/5' 
      : 'text-[#28374A]/40 hover:text-[#28374A] hover:bg-[#28374A]/[0.02]'
    }
  `}>
    <Icon size={18} strokeWidth={1.5} className="shrink-0" />
    
    {/* Inline label when expanded */}
    {expanded && label && (
      <span className={`text-[13px] tracking-tight transition-opacity duration-300 ${active ? 'font-semibold' : 'font-medium'}`}>
        {label}
      </span>
    )}
    
    {/* Tooltip when collapsed */}
    {!expanded && label && (
      <div className="absolute left-full ml-3 top-1/2 -translate-y-1/2 bg-[#28374A] text-white text-[10px] px-2.5 py-1.5 rounded-lg whitespace-nowrap opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none shadow-lg">
        {label}
      </div>
    )}
  </div>
);

