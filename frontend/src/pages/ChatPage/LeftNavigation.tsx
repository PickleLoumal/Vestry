import { useState } from 'react';
import { LayoutGrid, Database, Layers, PanelLeftClose, PanelLeft, Search, Plus, Image as ImageIcon } from 'lucide-react';
import { NavIcon } from './NavIcon';

const COLLAPSED_WIDTH = 68;
const EXPANDED_WIDTH = 256;

export const LeftNavigation = () => {
  const [isExpanded, setIsExpanded] = useState(false);
  const currentWidth = isExpanded ? EXPANDED_WIDTH : COLLAPSED_WIDTH;

  return (
    <div 
      className="fixed left-6 top-6 bottom-6 z-40 bg-white/80 backdrop-blur-sm rounded-3xl shadow-[0_8px_32px_rgba(0,0,0,0.08)] border border-black/[0.04] overflow-hidden"
      style={{ width: `${currentWidth}px` }}
    >
      <div className="flex flex-col h-full w-full py-3">
        {/* Toggle Button */}
        <button 
          onClick={() => setIsExpanded(!isExpanded)}
          className="w-10 h-10 mx-auto rounded-xl hover:bg-black/[0.04] active:bg-black/[0.08] flex items-center justify-center"
        >
          {isExpanded ? (
            <PanelLeftClose size={18} className="text-[#28374A]/50" />
          ) : (
            <PanelLeft size={18} className="text-[#28374A]/50" />
          )}
        </button>

        {/* Subtle Divider */}
        <div className="mx-4 my-2 h-[1px] bg-gradient-to-r from-transparent via-black/[0.06] to-transparent" />

        {/* Navigation Items */}
        <nav className="flex flex-col gap-1 px-2.5 mt-1 flex-1">
          <NavIcon icon={Plus} label="New Analysis" expanded={isExpanded} active />
          <NavIcon icon={Search} label="Search" expanded={isExpanded} />
          <NavIcon icon={LayoutGrid} label="Dashboard" expanded={isExpanded} />
          <NavIcon icon={Database} label="Ledger" expanded={isExpanded} />
          <NavIcon icon={Layers} label="Reports" expanded={isExpanded} />
          <NavIcon icon={ImageIcon} label="Visualizations" expanded={isExpanded} />
        </nav>

        {/* Subtle Divider */}
        <div className="mx-4 my-2 h-[1px] bg-gradient-to-r from-transparent via-black/[0.06] to-transparent" />

        {/* User Profile */}
        <div className="px-2.5 pb-1">
          <div 
            className={`flex items-center h-12 rounded-xl hover:bg-black/[0.04] active:bg-black/[0.08] cursor-pointer ${isExpanded ? 'px-3' : 'justify-center'}`}
          >
            <div className="w-9 h-9 bg-gradient-to-br from-[#28374A] to-[#1a252f] rounded-full flex items-center justify-center text-white text-xs font-medium shrink-0 shadow-sm">
              H
            </div>
            {isExpanded && (
              <div className="flex flex-col min-w-0 ml-3 overflow-hidden">
                <span className="text-[13px] font-medium text-[#28374A]/90 truncate leading-tight">
                  Henry J.
                </span>
                <span className="text-[10px] text-[#28374A]/40 truncate leading-tight font-medium tracking-[0.2em] uppercase">
                  Principal Counsel
                </span>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
