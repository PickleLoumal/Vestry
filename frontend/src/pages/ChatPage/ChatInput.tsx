import { useState, useEffect, useRef } from 'react';
import { ArrowUp } from 'lucide-react';
import GlassSurface from '@/components/ui/GlassSurface';

const INPUT_HEIGHT = 56;
const INPUT_MAX_WIDTH = 720;

interface ChatInputProps {
  input: string;
  setInput: (value: string) => void;
  isProcessing: boolean;
  handleSend: () => void;
}

export const ChatInput = ({ input, setInput, isProcessing, handleSend }: ChatInputProps) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState(INPUT_MAX_WIDTH);

  // Track container width for GlassSurface
  useEffect(() => {
    const updateWidth = () => {
      if (containerRef.current) {
        const width = Math.min(containerRef.current.offsetWidth, INPUT_MAX_WIDTH);
        setContainerWidth(width);
      }
    };
    
    updateWidth();
    window.addEventListener('resize', updateWidth);
    return () => window.removeEventListener('resize', updateWidth);
  }, []);

  return (
    <div className="absolute bottom-8 left-[100px] right-[360px] z-30 pointer-events-none">
      <div ref={containerRef} className="max-w-4xl mx-auto pointer-events-auto flex items-center gap-3">
        {/* Input pill */}
        <GlassSurface
          width={containerWidth}
          height={INPUT_HEIGHT}
          borderRadius={50}
          backgroundOpacity={0.8}
          saturation={0}
          borderWidth={0}
          brightness={55}
          opacity={0.98}
          blur={13}
          displace={2.7}
          distortionScale={-180}
          redOffset={17}
          greenOffset={17}
          blueOffset={20}
          className="flex-1"
        >
          <div className="flex items-center h-full w-full px-6">
            <input 
              className="flex-1 bg-transparent text-[15px] text-[#28374A] placeholder:text-[#28374A]/25 outline-none h-full focus-visible:outline-none"
              placeholder="Issue a directive…"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && !e.shiftKey && handleSend()}
              disabled={isProcessing}
              autoFocus
              aria-label="Message input"
              autoComplete="off"
            />
          </div>
        </GlassSurface>

        {/* Send button - separate floating circle */}
        <button 
          onClick={handleSend}
          disabled={isProcessing}
          aria-label={isProcessing ? "Processing…" : "Send message"}
          className={`
            w-14 h-14 rounded-full flex items-center justify-center shrink-0
            transition-all duration-200 ease-out
            focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#28374A] focus-visible:ring-offset-2
            ${isProcessing 
              ? 'bg-[#28374A]/20 cursor-not-allowed' 
              : 'bg-[#28374A] hover:bg-[#1A2530] hover:scale-105 active:scale-95'
            }
          `}
        >
          <ArrowUp 
            size={20} 
            strokeWidth={2.5}
            aria-hidden="true"
            className={`${isProcessing ? 'text-[#28374A]/40' : 'text-white'}`}
          />
        </button>
      </div>
    </div>
  );
};
