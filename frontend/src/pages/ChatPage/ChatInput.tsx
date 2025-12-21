import { ChevronRight } from 'lucide-react';

interface ChatInputProps {
  input: string;
  setInput: (value: string) => void;
  isProcessing: boolean;
  handleSend: () => void;
}

export const ChatInput = ({ input, setInput, isProcessing, handleSend }: ChatInputProps) => {
  return (
    <div className="absolute bottom-0 left-0 right-[320px] z-30 pointer-events-none">
      <div className="max-w-4xl mx-auto pb-12 pointer-events-auto px-12">
        <div className="bg-white border border-[#D3C7AD]/30 shadow-[0_12px_40px_-12px_rgba(0,0,0,0.06)] flex items-center transition-all hover:shadow-[0_16px_48px_-12px_rgba(0,0,0,0.1)] hover:border-[#D0D0D0]">
          <div className="w-14 h-14 flex items-center justify-center border-r border-[#D3C7AD]/30 bg-[#FDFBF7] text-[#28374A]/40">
            <ChevronRight size={18} strokeWidth={1.5} />
          </div>
          <input 
            className="flex-1 bg-transparent text-lg font-serif text-[#28374A] placeholder:text-[#D3C7AD] outline-none h-14 px-6"
            placeholder="Issue a directive..."
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && handleSend()}
            disabled={isProcessing}
            autoFocus
          />
          <button 
            onClick={handleSend}
            disabled={isProcessing}
            className="h-14 px-8 bg-[#28374A] text-white text-[10px] font-bold font-mono uppercase tracking-[0.2em] hover:bg-[#1A2530] transition-colors disabled:bg-[#D3C7AD] disabled:cursor-not-allowed"
          >
            {isProcessing ? 'Processing' : 'Execute'}
          </button>
        </div>
      </div>
    </div>
  );
};

