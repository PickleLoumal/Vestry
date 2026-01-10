import type { LucideIcon } from 'lucide-react';

interface NavIconProps {
  icon: LucideIcon;
  active?: boolean;
  label?: string;
  expanded?: boolean;
}

export const NavIcon = ({ icon: Icon, active, label, expanded }: NavIconProps) => (
  <div className={`
    flex items-center gap-2 h-9 px-2.5 rounded-lg cursor-pointer group relative
    ${active ? 'bg-black/10 text-black' : 'text-black/50 hover:bg-black/5 hover:text-black/70'}
  `}>
    <Icon size={18} strokeWidth={2} className="shrink-0" />
    {expanded && (
      <span className={`text-[13px] truncate ${active ? 'font-medium' : ''}`}>{label}</span>
    )}
    {!expanded && label && (
      <div className="absolute left-full ml-2 px-2 py-1 bg-black text-white text-xs rounded-md whitespace-nowrap opacity-0 group-hover:opacity-100 pointer-events-none z-50">
        {label}
      </div>
    )}
  </div>
);
