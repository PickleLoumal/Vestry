import type { LucideIcon } from 'lucide-react';

interface NavIconProps {
  icon: LucideIcon;
  active?: boolean;
  label?: string;
  expanded?: boolean;
}

export const NavIcon = ({ icon: Icon, active, label, expanded }: NavIconProps) => (
  <div className={`
    flex items-center h-11 rounded-xl cursor-pointer group relative
    ${expanded ? 'gap-3 px-3.5' : 'justify-center'}
    ${active 
      ? 'bg-[#28374A]/[0.08] text-[#28374A]' 
      : 'text-[#28374A]/50 hover:bg-black/[0.04] hover:text-[#28374A]/80 active:bg-black/[0.08]'
    }
  `}>
    <Icon size={19} strokeWidth={active ? 2.2 : 1.8} className="shrink-0" />
    {expanded && (
      <span className={`text-[13px] truncate ${active ? 'font-semibold' : 'font-medium'}`}>
        {label}
      </span>
    )}
    {/* Tooltip for collapsed state */}
    {!expanded && label && (
      <div className="
        absolute left-full ml-3 px-3 py-1.5 
        bg-[#28374A]/95 backdrop-blur-sm text-white/90 text-[11px] font-medium
        rounded-lg whitespace-nowrap 
        opacity-0 group-hover:opacity-100 
        pointer-events-none z-50
        shadow-lg shadow-black/10
      ">
        {label}
        <div className="absolute left-0 top-1/2 -translate-x-1 -translate-y-1/2 w-2 h-2 bg-[#28374A]/95 rotate-45" />
      </div>
    )}
  </div>
);
