import { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import GlassSurface from '@/components/ui/GlassSurface';

const INPUT_HEIGHT = 60;
const INPUT_MAX_WIDTH = 800;

interface ChatInputProps {
  input: string;
  setInput: (value: string) => void;
  isProcessing: boolean;
  handleSend: () => void;
}

export const ChatInput = ({ input, setInput, isProcessing, handleSend }: ChatInputProps) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const [containerWidth, setContainerWidth] = useState(INPUT_MAX_WIDTH);
  const [isFocused, setIsFocused] = useState(false);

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

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="w-full pointer-events-none">
      <div ref={containerRef} className="max-w-4xl mx-auto pointer-events-auto flex items-end gap-3">
        {/* Input pill */}
        <div className="flex-1 relative">
          <motion.div
            animate={{
              scale: isFocused ? 1.005 : 1,
            }}
            transition={{ duration: 0.4, ease: [0.23, 1, 0.32, 1] }}
            className="rounded-[2px] overflow-hidden"
          >
            <GlassSurface
              width={containerWidth}
              height={INPUT_HEIGHT}
              borderRadius={2}
              backgroundOpacity={0.95}
              saturation={0}
              borderWidth={1}
              brightness={55}
              opacity={1}
              blur={20}
              displace={1}
              distortionScale={-80}
              redOffset={5}
              greenOffset={5}
              blueOffset={6}
              className="w-full"
            >
              <div className="flex items-center h-full w-full px-6 gap-3">
                <input 
                  className="flex-1 bg-transparent text-[16px] text-[#18181b] placeholder:text-zinc-300 outline-none h-full focus-visible:outline-none font-sans font-normal tracking-[-0.01em]"
                  placeholder="Issue a directive…"
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={onKeyDown}
                  onFocus={() => setIsFocused(true)}
                  onBlur={() => setIsFocused(false)}
                  disabled={isProcessing}
                  autoFocus
                  aria-label="Message input"
                  autoComplete="off"
                  spellCheck={false}
                />
                
                <AnimatePresence>
                  {input.length > 0 && !isProcessing && (
                    <motion.div
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0 }}
                      className="flex items-center gap-1.5 px-2 py-1 text-zinc-300"
                    >
                      <span className="text-[10px] font-medium uppercase tracking-[0.2em]">Return</span>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            </GlassSurface>
          </motion.div>
        </div>

        {/* Send button - separate floating circle */}
        <button 
          onClick={handleSend}
          disabled={isProcessing || !input.trim()}
          aria-label={isProcessing ? "Processing…" : "Send message"}
          className={`
            w-[60px] h-[60px] rounded-sm flex items-center justify-center shrink-0
            transition-all duration-500 ease-[cubic-bezier(0.23,1,0.32,1)]
            focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-zinc-900 focus-visible:ring-offset-2
            ${isProcessing || !input.trim()
              ? 'bg-zinc-50 text-zinc-200 cursor-not-allowed' 
              : 'bg-zinc-900 text-white hover:bg-black active:scale-95'
            }
          `}
        >
          <AnimatePresence mode="wait">
            {isProcessing ? (
              <motion.div
                key="loading"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="w-4 h-4 border border-zinc-400 border-t-transparent rounded-full animate-spin"
              />
            ) : (
              <motion.div
                key="arrow"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="text-[10px] font-medium uppercase tracking-[0.2em]"
              >
                Send
              </motion.div>
            )}
          </AnimatePresence>
        </button>
      </div>
    </div>
  );
};
