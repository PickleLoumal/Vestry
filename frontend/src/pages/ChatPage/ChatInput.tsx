import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Mic, ArrowUp, ChevronDown, Plus, Wrench, X, ReceiptText } from 'lucide-react';

// ── Brand icons (inline SVG, monochrome) ──

const GrokIcon = ({ size = 16 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0.36 0.5 33.33 32" fill="currentColor" xmlns="http://www.w3.org/2000/svg">
    <path d="M13.2371 21.0407L24.3186 12.8506C24.8619 12.4491 25.6384 12.6057 25.8973 13.2294C27.2597 16.5185 26.651 20.4712 23.9403 23.1851C21.2297 25.8989 17.4581 26.4941 14.0108 25.1386L10.2449 26.8843C15.6463 30.5806 22.2053 29.6665 26.304 25.5601C29.5551 22.3051 30.562 17.8683 29.6205 13.8673L29.629 13.8758C28.2637 7.99809 29.9647 5.64871 33.449 0.844576C33.5314 0.730667 33.6139 0.616757 33.6964 0.5L29.1113 5.09055V5.07631L13.2343 21.0436" />
    <path d="M10.9503 23.0313C7.07343 19.3235 7.74185 13.5853 11.0498 10.2763C13.4959 7.82722 17.5036 6.82767 21.0021 8.2971L24.7595 6.55998C24.0826 6.07017 23.215 5.54334 22.2195 5.17313C17.7198 3.31926 12.3326 4.24192 8.67479 7.90126C5.15635 11.4239 4.0499 16.8403 5.94992 21.4622C7.36924 24.9165 5.04257 27.3598 2.69884 29.826C1.86829 30.7002 1.0349 31.5745 0.36364 32.5L10.9474 23.0341" />
  </svg>
);

const GeminiIcon = ({ size = 16 }: { size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" xmlns="http://www.w3.org/2000/svg">
    <path d="M12 2a9.96 9.96 0 0 1 6.29 2.226a1 1 0 0 1 .04 1.52l-1.51 1.362a1 1 0 0 1 -1.265 .06a6 6 0 1 0 2.103 6.836l.001 -.004h-3.66a1 1 0 0 1 -.992 -.883l-.007 -.117v-2a1 1 0 0 1 1 -1h6.945a1 1 0 0 1 .994 .89c.04 .367 .061 .737 .061 1.11c0 5.523 -4.477 10 -10 10s-10 -4.477 -10 -10s4.477 -10 10 -10z" />
  </svg>
);


// ── Model definitions ──
const MODELS: { id: string; model: string; label: string; icon: (size?: number) => ReactNode }[] = [
  { id: 'xai',    model: 'grok-4.20-0309-non-reasoning',         label: 'Grok 4.2 Fast',   icon: (s) => <GrokIcon size={s} /> },
  { id: 'gemini', model: 'gemini-3-flash-preview', label: 'Gemini 3 Flash',  icon: (s) => <GeminiIcon size={s} /> },
];

// ── Tool definitions ──
const TOOLS = [
  { id: 'smart-log', label: 'Smart Log', icon: ReceiptText, prompt: '帮我记一笔账：' },
] as const;

type ToolId = (typeof TOOLS)[number]['id'];

interface ChatInputProps {
  input: string;
  setInput: (value: string) => void;
  isProcessing: boolean;
  handleSend: () => void;
  provider: string;
  onProviderChange: (provider: string) => void;
  dropUp?: boolean;
}

export const ChatInput = ({ input, setInput, isProcessing, handleSend, provider, onProviderChange, dropUp = false }: ChatInputProps) => {
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [showModelMenu, setShowModelMenu] = useState(false);
  const [showToolMenu, setShowToolMenu] = useState(false);
  const [activeTools, setActiveTools] = useState<Set<ToolId>>(new Set());
  const modelMenuRef = useRef<HTMLDivElement>(null);
  const toolMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto';
      const scrollHeight = textareaRef.current.scrollHeight;
      textareaRef.current.style.height = `${Math.min(scrollHeight, 200)}px`;
    }
  }, [input]);

  // Close menus on outside click
  useEffect(() => {
    if (!showModelMenu && !showToolMenu) return;
    const handler = (e: MouseEvent) => {
      if (showModelMenu && modelMenuRef.current && !modelMenuRef.current.contains(e.target as Node)) {
        setShowModelMenu(false);
      }
      if (showToolMenu && toolMenuRef.current && !toolMenuRef.current.contains(e.target as Node)) {
        setShowToolMenu(false);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [showModelMenu, showToolMenu]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (input.trim() && !isProcessing) handleSend();
    }
  };

  const toggleTool = (toolId: ToolId) => {
    setActiveTools(prev => {
      const next = new Set(prev);
      if (next.has(toolId)) {
        next.delete(toolId);
      } else {
        next.add(toolId);
        // Prefill prompt when activating
        const tool = TOOLS.find(t => t.id === toolId);
        if (tool && !input.includes(tool.prompt)) {
          setInput(input ? input + '\n' + tool.prompt : tool.prompt);
        }
      }
      return next;
    });
    setShowToolMenu(false);
  };

  const removeTool = (toolId: ToolId) => {
    setActiveTools(prev => {
      const next = new Set(prev);
      next.delete(toolId);
      return next;
    });
  };

  const current = MODELS.find(m => m.id === provider) ?? MODELS[0];

  return (
    <div className="w-full pointer-events-none flex flex-col items-center">
      <div className="w-full max-w-3xl pointer-events-auto relative">
        <div className={`
          relative flex flex-col p-2 pl-5
          bg-white
          rounded-[22px]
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
              max-h-[200px] py-2.5 pr-2
              disabled:opacity-50 disabled:cursor-not-allowed
            "
            placeholder="Ask your money anything"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={onKeyDown}
            disabled={isProcessing}
            autoFocus
            spellCheck={false}
          />
          
          {/* Bottom row */}
          <div className="flex items-center justify-between pb-1.5 pr-1">
            {/* Left: + button, tools menu, active tool pills */}
            <div className="flex items-center gap-1">
              {/* + button */}
              <button
                type="button"
                className="p-2 rounded-full text-zinc-400 hover:text-zinc-600 hover:bg-zinc-100 transition-colors"
                aria-label="Add attachment"
              >
                <Plus size={18} strokeWidth={2} />
              </button>

              {/* Tools dropdown */}
              <div className="relative" ref={toolMenuRef}>
                <button
                  type="button"
                  onClick={() => setShowToolMenu(prev => !prev)}
                  className="p-2 rounded-full text-zinc-400 hover:text-zinc-600 hover:bg-zinc-100 transition-colors"
                  aria-label="Tools"
                >
                  <Wrench size={17} strokeWidth={2} />
                </button>

                {showToolMenu && (
                  <div className={`absolute left-0 w-48 bg-white rounded-xl shadow-[0_8px_30px_rgba(0,0,0,0.12),0_0_1px_rgba(0,0,0,0.1)] py-1.5 z-50 ${dropUp ? 'bottom-full mb-2' : 'top-full mt-2'}`}>
                    <div className="px-3 py-2 text-[11px] font-medium text-zinc-400">
                      tools
                    </div>
                    {TOOLS.map((t) => {
                      const Icon = t.icon;
                      const isActive = activeTools.has(t.id);
                      return (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => toggleTool(t.id)}
                          className={`
                            w-full flex items-center gap-2.5 px-3 py-2.5 text-left text-[13px]
                            transition-colors
                            ${isActive
                              ? 'text-zinc-900 bg-zinc-50'
                              : 'text-zinc-600 hover:bg-zinc-50'
                            }
                          `}
                        >
                          <span className="text-zinc-400"><Icon size={16} strokeWidth={2} /></span>
                          {t.label}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* Active tool pills */}
              {TOOLS.filter(t => activeTools.has(t.id)).map((t) => {
                const Icon = t.icon;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => removeTool(t.id)}
                    className="flex items-center gap-1 pl-2 pr-1.5 py-1 rounded-full bg-zinc-100 text-zinc-600 hover:bg-zinc-200 transition-colors group"
                  >
                    <span className="text-zinc-400"><Icon size={14} strokeWidth={2} /></span>
                    <span className="text-[12px]">{t.label}</span>
                    <X size={12} strokeWidth={2} className="text-zinc-400 group-hover:text-zinc-600" />
                  </button>
                );
              })}
            </div>

            {/* Right: model + mic + send */}
            <div className="flex items-center gap-1">
              {/* Model selector */}
              <div className="relative" ref={modelMenuRef}>
                <button
                  type="button"
                  onClick={() => setShowModelMenu(prev => !prev)}
                  className="
                    flex items-center gap-1.5 px-3 py-1.5
                    rounded-full hover:bg-zinc-100
                    transition-colors select-none
                    text-zinc-500
                  "
                >
                  <span className="shrink-0">{current.icon(14)}</span>
                  <span className="text-[13px]">{current.label}</span>
                  <ChevronDown
                    size={12}
                    strokeWidth={2}
                    className={`text-zinc-400 transition-transform duration-150 ${showModelMenu ? 'rotate-180' : ''}`}
                  />
                </button>

                {showModelMenu && (
                  <div className={`absolute right-0 w-56 bg-white rounded-xl shadow-[0_8px_30px_rgba(0,0,0,0.12),0_0_1px_rgba(0,0,0,0.1)] py-1.5 z-50 ${dropUp ? 'bottom-full mb-2' : 'top-full mt-2'}`}>
                    <div className="px-3 py-2 text-[11px] font-medium text-zinc-400">
                      model
                    </div>
                    {MODELS.map((m) => (
                      <button
                        key={m.id}
                        type="button"
                        onClick={() => {
                          onProviderChange(m.id);
                          setShowModelMenu(false);
                        }}
                        className={`
                          w-full flex items-center gap-2.5 px-3 py-2.5 text-left text-[13px]
                          transition-colors
                          ${provider === m.id 
                            ? 'text-zinc-900 bg-zinc-50' 
                            : 'text-zinc-600 hover:bg-zinc-50'
                          }
                        `}
                      >
                        <span className="shrink-0">{m.icon(16)}</span>
                        {m.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              {/* Mic */}
              <button 
                className="p-2 text-zinc-400 hover:text-zinc-600 transition-colors rounded-full hover:bg-zinc-100"
                type="button"
                aria-label="Voice input"
              >
                <Mic size={20} strokeWidth={2} />
              </button>

              {/* Send */}
              <button
                onClick={() => { if (input.trim() && !isProcessing) handleSend(); }}
                disabled={!input.trim() || isProcessing}
                className={`
                  flex items-center justify-center
                  w-8 h-8 rounded-full
                  transition-colors duration-150
                  ${input.trim() && !isProcessing
                    ? 'bg-zinc-900 text-white hover:bg-zinc-700' 
                    : 'bg-zinc-200 text-zinc-400 cursor-not-allowed'
                  }
                `}
                aria-label="Send message"
              >
                <ArrowUp size={18} strokeWidth={2} />
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
