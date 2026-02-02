import { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';

interface ChatInputProps {
  input: string;
  setInput: (value: string) => void;
  isProcessing: boolean;
  handleSend: () => void;
}

export const ChatInput = ({ input, setInput, isProcessing, handleSend }: ChatInputProps) => {
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // Auto-resize textarea
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 200)}px`;
    }
  }, [input]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSend();
    }
  };

  return (
    <div className="w-full pointer-events-none flex flex-col items-center">
      <div className="w-full max-w-3xl pointer-events-auto relative">
        <div className={`
          relative flex items-end gap-3 p-4
          bg-white
          border transition-all duration-300 ease-[cubic-bezier(0.23,1,0.32,1)]
          rounded-[12px]
          shadow-[0_2px_8px_rgba(0,0,0,0.04)]
          ${isProcessing 
            ? 'border-zinc-100 bg-zinc-50/50' 
            : 'border-black/5 hover:border-black/10 focus-within:border-black/10 focus-within:shadow-[0_4px_12px_rgba(0,0,0,0.06)]'
          }
        `}>
          <textarea
            ref={textareaRef}
            rows={1}
            className="
              w-full bg-transparent 
              text-[16px] text-zinc-900 placeholder:text-zinc-400
              resize-none outline-none 
              font-sans font-normal tracking-[-0.01em] leading-[1.5]
              max-h-[200px] py-1 pl-2
              disabled:opacity-50 disabled:cursor-not-allowed
            "
            placeholder="Issue a directive…"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKeyDown}
            disabled={isProcessing}
            autoFocus
            spellCheck={false}
          />
          
          {/* Minimal Status Indicator - Text Only */}
          <div className="pb-2 pr-2 shrink-0">
             <AnimatePresence mode="wait">
                {isProcessing ? (
                  <motion.span
                    key="processing"
                    initial={{ opacity: 0 }}
                    animate={{ opacity: 1 }}
                    exit={{ opacity: 0 }}
                    className="text-[11px] text-zinc-400"
                  >
                    processing
                  </motion.span>
                ) : input.length > 0 ? (
                  <motion.span
                    key="return"
                    initial={{ opacity: 0, x: 10 }}
                    animate={{ opacity: 1, x: 0 }}
                    exit={{ opacity: 0, x: 10 }}
                    className="text-[11px] text-zinc-300 select-none"
                  >
                    return
                  </motion.span>
                ) : null}
             </AnimatePresence>
          </div>
        </div>
      </div>
    </div>
  );
};
