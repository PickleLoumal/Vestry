import { useState } from 'react';
import { LayoutGrid, Database, Layers, ChevronRight, ChevronLeft, ShieldCheck, Search, Plus, Image as ImageIcon } from 'lucide-react';
import { NavIcon } from './NavIcon';
import GlassSurface from '@/components/ui/GlassSurface';

const COLLAPSED_WIDTH = 60;
const EXPANDED_WIDTH = 260;

export const LeftNavigation = () => {
  const [isExpanded, setIsExpanded] = useState(false);
  
  const currentWidth = isExpanded ? EXPANDED_WIDTH : COLLAPSED_WIDTH;

  return (
    <div className="fixed left-0 top-0 bottom-0 z-40 h-screen transition-all duration-500 ease-[cubic-bezier(0.23,1,0.32,1)]">
      <div 
        className="h-full transition-all duration-500 ease-[cubic-bezier(0.23,1,0.32,1)]"
        style={{ width: `${currentWidth}px` }}
      >
        <GlassSurface
          width={currentWidth}
          height="100%"
          borderRadius={0}
          backgroundOpacity={0}
          saturation={0}
          borderWidth={0}
          brightness={50}
          opacity={0.98}
          blur={13}
          displace={2.7}
          distortionScale={-180}
          redOffset={17}
          greenOffset={17}
          blueOffset={20}
          className="pointer-events-auto border-r border-[#28374A]/5"
          style={{ height: '100%' }}
        >
          <div className="flex flex-col py-6 h-full">
            {/* Header: Logo & Toggle */}
            <div className={`flex items-center mb-10 ${isExpanded ? 'px-6 justify-between' : 'justify-center flex-col gap-4'}`}>
              <div className={`flex items-center ${isExpanded ? 'gap-3' : 'justify-center'}`}>
                <div className="w-8 h-8 bg-[#28374A] text-white flex items-center justify-center font-bold text-lg rounded-xl shrink-0 shadow-sm">
                  V
                </div>
                {isExpanded && (
                  <span className="text-base font-bold text-[#28374A] tracking-tight font-serif">
                    Vestry
                  </span>
                )}
              </div>
              
              <button 
                onClick={() => setIsExpanded(!isExpanded)}
                className={`w-6 h-6 rounded-full bg-[#28374A]/5 hover:bg-[#28374A]/10 flex items-center justify-center transition-all duration-300 ${isExpanded ? '' : ''}`}
              >
                {isExpanded ? (
                  <ChevronLeft size={14} className="text-[#28374A]/60" />
                ) : (
                  <ChevronRight size={14} className="text-[#28374A]/60" />
                )}
              </button>
            </div>
            
            {/* Primary Actions (Like Reference) */}
            <div className={`flex flex-col gap-2 mb-8 ${isExpanded ? 'px-4' : 'items-center'}`}>
               <NavIcon icon={Plus} label="New Analysis" expanded={isExpanded} active />
               <NavIcon icon={Search} label="Search History" expanded={isExpanded} />
            </div>

            {/* Divider */}
            <div className={`h-px bg-[#28374A]/5 mx-6 mb-8 ${isExpanded ? '' : 'mx-4'}`} />
            
            {/* Main Navigation */}
            <nav className={`flex flex-col gap-1 flex-1 ${isExpanded ? 'px-4' : 'items-center'}`}>
              <div className={`mb-2 px-3 ${isExpanded ? 'block' : 'hidden'}`}>
                <span className="text-[10px] font-bold text-[#28374A]/30 uppercase tracking-widest">Workspace</span>
              </div>
              <NavIcon icon={LayoutGrid} label="Dashboard" expanded={isExpanded} />
              <NavIcon icon={Database} label="Ledger" expanded={isExpanded} />
              <NavIcon icon={Layers} label="Reports" expanded={isExpanded} />
              <NavIcon icon={ImageIcon} label="Visualizations" expanded={isExpanded} />
            </nav>
            
            {/* User Profile - Bottom Section */}
            <div className={`mt-auto pt-6 border-t border-[#28374A]/5 ${isExpanded ? 'px-6' : 'px-3 items-center flex flex-col'}`}>
              <div className={`flex items-center gap-3 ${isExpanded ? '' : 'justify-center'}`}>
                {/* Avatar */}
                <div className="relative shrink-0 cursor-pointer group">
                  <div className="w-9 h-9 bg-[#28374A] rounded-full flex items-center justify-center text-white text-sm font-medium shadow-sm group-hover:shadow-md transition-all">
                    H
                  </div>
                  <div className="absolute -bottom-0.5 -right-0.5 w-3.5 h-3.5 bg-white rounded-full flex items-center justify-center shadow-sm border border-[#D3C7AD]/30">
                    <ShieldCheck size={8} className="text-emerald-600" />
                  </div>
                </div>
                
                {/* User Info - Only when expanded */}
                {isExpanded && (
                  <div className="flex flex-col gap-0.5 min-w-0 overflow-hidden cursor-pointer">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold text-[#28374A] truncate">Henry J.</span>
                      <span className="text-[8px] font-mono bg-[#28374A]/5 px-1.5 py-0.5 rounded text-[#28374A]/50 tracking-tight uppercase font-bold shrink-0">PRO</span>
                    </div>
                    <span className="text-[10px] text-[#28374A]/40 font-medium truncate">Principal Counsel</span>
                  </div>
                )}
              </div>
            </div>
          </div>
        </GlassSurface>
      </div>
    </div>
  );
};

