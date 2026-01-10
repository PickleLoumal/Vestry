import { useState } from 'react';
import { LayoutGrid, Database, Layers, ChevronRight, ChevronLeft, Search, Plus, Image as ImageIcon } from 'lucide-react';
import { NavIcon } from './NavIcon';

const COLLAPSED_WIDTH = 52;
const EXPANDED_WIDTH = 240;

export const LeftNavigation = () => {
  const [isExpanded, setIsExpanded] = useState(false);

  return (
    <div 
      className="fixed left-0 top-0 h-screen bg-white/80 backdrop-blur-xl border-r border-black/5 z-40 flex flex-col"
      style={{ width: isExpanded ? EXPANDED_WIDTH : COLLAPSED_WIDTH }}
    >
      {/* Toggle Button */}
      <button 
        onClick={() => setIsExpanded(!isExpanded)}
        className="w-9 h-9 m-1.5 rounded-lg hover:bg-black/5 flex items-center justify-center"
      >
        {isExpanded ? (
          <ChevronLeft size={18} className="text-black/40" />
        ) : (
          <ChevronRight size={18} className="text-black/40" />
        )}
      </button>

      {/* Navigation Items */}
      <nav className="flex flex-col gap-0.5 p-1.5 mt-2">
        <NavIcon icon={Plus} label="New Analysis" expanded={isExpanded} active />
        <NavIcon icon={Search} label="Search" expanded={isExpanded} />
        <NavIcon icon={LayoutGrid} label="Dashboard" expanded={isExpanded} />
        <NavIcon icon={Database} label="Ledger" expanded={isExpanded} />
        <NavIcon icon={Layers} label="Reports" expanded={isExpanded} />
        <NavIcon icon={ImageIcon} label="Visualizations" expanded={isExpanded} />
      </nav>

      {/* User Profile */}
      <div className="mt-auto p-1.5 border-t border-black/5">
        <div className="flex items-center h-9 px-2.5 rounded-lg hover:bg-black/5 cursor-pointer">
          <div className="w-8 h-8 bg-[#28374A] rounded-full flex items-center justify-center text-white text-xs font-medium shrink-0">
            H
          </div>
          {isExpanded && (
            <div className="flex flex-col min-w-0 ml-2">
              <span className="text-[13px] font-medium text-black/80 truncate">Henry J.</span>
              <span className="text-[10px] text-black/40 truncate">Principal Counsel</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
