import type { LucideIcon } from 'lucide-react';

interface NavIconProps {
  icon: LucideIcon;
  active?: boolean;
  label?: string;
}

export const NavIcon = ({ icon: Icon, active, label }: NavIconProps) => (
  <div className={`
    p-3 cursor-pointer transition-all duration-300 border-l-2 group relative
    ${active ? 'text-[#28374A] border-[#28374A] pl-4' : 'text-[#28374A]/40 border-transparent hover:text-[#28374A] hover:pl-4'}
  `}>
    <Icon size={20} strokeWidth={1.5} />
    {label && (
      <div className="absolute left-full ml-2 top-1/2 -translate-y-1/2 bg-[#28374A] text-white text-[9px] px-2 py-1 whitespace-nowrap opacity-0 group-hover:opacity-100 transition-opacity pointer-events-none">
        {label}
      </div>
    )}
  </div>
);

