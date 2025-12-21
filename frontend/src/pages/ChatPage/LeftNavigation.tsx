import { LayoutGrid, Database, Layers, Menu } from 'lucide-react';
import { NavIcon } from './NavIcon';
import { THEME } from './constants';

export const LeftNavigation = () => {
  return (
    <div className={`w-[80px] flex flex-col items-center py-6 border-r ${THEME.line} bg-white z-30 shrink-0`}>
      <div className="w-10 h-10 bg-[#28374A] text-white flex items-center justify-center font-serif font-bold text-xl mb-16">V</div>
      
      <nav className="flex flex-col gap-2 w-full items-center flex-1">
        <NavIcon icon={LayoutGrid} active label="Dashboard" />
        <NavIcon icon={Database} label="Ledger" />
        <NavIcon icon={Layers} label="Reports" />
      </nav>
      
      <div className="mt-auto pb-8 opacity-40 hover:opacity-100 transition-opacity cursor-pointer">
        <Menu size={20} strokeWidth={1.5} />
      </div>
    </div>
  );
};

