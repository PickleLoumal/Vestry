import { useState, useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Mic, ArrowUp, Check } from 'lucide-react';

interface ChatInputProps {
  input: string;
  setInput: (value: string) => void;
  isProcessing: boolean;
  handleSend: () => void;
}

export const ChatInput = ({ input, setInput, isProcessing, handleSend }: ChatInputProps) => {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [isSent, setIsSent] = useState(false);
  const [isMultiLine, setIsMultiLine] = useState(false);

  // Auto-resize textarea and detect multi-line
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      const scrollHeight = textareaRef.current.scrollHeight;
      textareaRef.current.style.height = `${Math.min(scrollHeight, 200)}px`;
      // Single line is ~40px, multi-line is >50px
      setIsMultiLine(scrollHeight > 50);
    }
  }, [input]);

  // Reset sent state when input changes
  useEffect(() => {
    if (input) {
      setIsSent(false);
    }
  }, [input]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSendClick();
    }
  };

  const handleSendClick = () => {
    if (!input.trim() || isProcessing) return;
    handleSend();
    setIsSent(true);
    // Reset sent state after animation
    setTimeout(() => setIsSent(false), 2000);
  };

  return (
    <div className="w-full pointer-events-none flex flex-col items-center">
      <div className="w-full max-w-3xl pointer-events-auto relative">
        <div className={`
          relative flex ${isMultiLine ? 'flex-col' : 'items-end'} gap-2 p-2 pl-6
          bg-white
          transition-all duration-300 ease-[cubic-bezier(0.23,1,0.32,1)]
          rounded-[26px]
          shadow-[0_2px_8px_rgba(0,0,0,0.05),0_0_1px_rgba(0,0,0,0.1)]
          ${isProcessing 
            ? 'bg-zinc-50/50' 
            : 'focus-within:shadow-[0_4px_12px_rgba(0,0,0,0.08),0_0_1px_rgba(0,0,0,0.1)]'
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
              max-h-[200px] py-2.5
              disabled:opacity-50 disabled:cursor-not-allowed
            "
            placeholder="Ask your money anything..."
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKeyDown}
            disabled={isProcessing}
            autoFocus
            spellCheck={false}
          />
          
          {/* Actions - inline when single line, full row when multi-line */}
          <div className={`
            flex items-center gap-1
            ${isMultiLine ? 'w-full justify-end pr-2 pb-1' : 'pb-1.5 pr-1.5'}
          `}>
             {/* Mic Button */}
             <button 
               className="p-2 text-zinc-400 hover:text-zinc-600 transition-colors rounded-full hover:bg-zinc-100"
               type="button"
               aria-label="Voice input"
             >
               <Mic size={20} strokeWidth={2} />
             </button>

             {/* Send Button */}
             <button
               onClick={handleSendClick}
               disabled={!input.trim() && !isSent}
               className={`
                 flex items-center justify-center
                 w-8 h-8 rounded-full
                 transition-all duration-200
                 ${(input.trim() && !isProcessing) || isSent
                   ? 'text-zinc-900 hover:bg-zinc-100' 
                   : 'text-zinc-300 cursor-not-allowed'
                 }
               `}
               aria-label="Send message"
             >
               <AnimatePresence mode="wait" initial={false}>
                 {isSent ? (
                   <motion.div
                     key="check"
                     initial={{ scale: 0.5, opacity: 0 }}
                     animate={{ scale: 1, opacity: 1 }}
                     exit={{ scale: 0.5, opacity: 0 }}
                     transition={{ duration: 0.2 }}
                   >
                     <Check size={20} strokeWidth={1.5} />
                   </motion.div>
                 ) : (
                   <motion.div
                     key="arrow"
                     initial={{ scale: 0.5, opacity: 0 }}
                     animate={{ scale: 1, opacity: 1 }}
                     exit={{ scale: 0.5, opacity: 0 }}
                     transition={{ duration: 0.2 }}
                   >
                     <ArrowUp size={20} strokeWidth={1.5} />
                   </motion.div>
                 )}
               </AnimatePresence>
             </button>
          </div>
        </div>
      </div>
    </div>
  );
};
