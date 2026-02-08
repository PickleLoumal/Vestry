import { CheckIcon } from '@/components/ui/Icons';
import type { ChatMessage } from './types';
import type { LogChunk } from '@/shared/api/streaming';
import { Markdown } from '@/components/widgets/Markdown';
import { ThinkingBlock } from './ThinkingBlock';

interface TranscriptRowProps {
  msg: ChatMessage;
}

export const TranscriptRow = ({ msg }: TranscriptRowProps) => {
  const isUser = msg.role === 'user';
  
  // User message - Right aligned, minimal style
  if (isUser) {
    return (
      <div className="py-1 flex justify-end">
        <div className="text-[16px] font-normal leading-relaxed text-zinc-900 whitespace-pre-wrap max-w-4xl text-right">
          {msg.content}
        </div>
      </div>
    );
  }

  // System/Loading message - Thinking block + streaming markdown
  if (msg.isLoading) {
    // Convert legacy streamingEvents to LogChunk format for backward compatibility
    const thinkingSteps: LogChunk[] = msg.thinkingSteps ?? (
      msg.streamingEvents?.map(event => ({
        type: 'log' as const,
        agent: (event.agent?.toLowerCase() || 'orchestrator') as LogChunk['agent'],
        action: event.message,
        timestamp: event.timestamp ? new Date(event.timestamp).getTime() : undefined,
        elapsed_ms: event.elapsed_ms,
      })) ?? []
    );

    const hasStreamingContent = !!msg.streamingMarkdown;
    
    return (
      <div className="py-1">
        <ThinkingBlock 
          steps={thinkingSteps}
          startTime={msg.thinkingStartTime ?? Date.now()}
          isComplete={false}
          placeholderText={hasStreamingContent ? undefined : (msg.content || 'Initiating analysis…')}
        />
        {/* Token-by-token streaming content — renders as markdown arrives */}
        {hasStreamingContent && (
          <div className="mt-4 max-w-5xl">
            <Markdown content={msg.streamingMarkdown!} />
          </div>
        )}
      </div>
    );
  }

  // Check if we have thinking steps to display (OpenAI style - above content)
  const hasThinkingSteps = msg.thinkingSteps && msg.thinkingSteps.length > 0;

  const messageBody = msg.markdown ?? msg.content;

  // Extract domain from URL
  const getDomain = (url: string): string => {
    try {
      return new URL(url).hostname.replace('www.', '');
    } catch {
      return url.slice(0, 30);
    }
  };

  // Check if we have sources to display
  const hasSourceUrls = msg.sourceUrls && msg.sourceUrls.length > 0;

  // Markdown response
  return (
    <div className="py-1">
      {/* Thinking Block - OpenAI style, above content */}
      {hasThinkingSteps && (
        <div className="mb-6">
          <ThinkingBlock 
            steps={msg.thinkingSteps!}
            startTime={msg.thinkingStartTime ?? Date.now()}
            isComplete={true}
          />
        </div>
      )}
      
      <div className="max-w-5xl">
        <Markdown content={messageBody} formulas={msg.formulas} references={msg.references} />
      </div>

      {/* Footer: Verified + Source Stack */}
      {(msg.verified || hasSourceUrls) && (
        <div className="mt-8 flex items-center gap-4">
          {/* Verified */}
          {msg.verified && (
            <div className="flex items-center gap-2 group cursor-pointer">
              <div className="w-4 h-4 rounded-full border border-zinc-200 flex items-center justify-center bg-white group-hover:bg-emerald-50 group-hover:border-emerald-100 transition-colors">
                <CheckIcon className="w-2.5 h-2.5 text-zinc-400 group-hover:text-emerald-600 transition-colors" strokeWidth={2} />
              </div>
              <span className="text-[11px] text-zinc-500 group-hover:text-zinc-600">
                Verified
              </span>
            </div>
          )}

          {/* Source Stack - Icon Stack */}
          {hasSourceUrls && (
            <div className="flex items-center gap-2">
              <div className="flex items-center -space-x-1.5">
                {msg.sourceUrls!.slice(0, 5).map((url, idx) => {
                  const domain = getDomain(url);
                  const faviconUrl = `https://www.google.com/s2/favicons?domain=${domain}&sz=16`;
                  return (
                    <a
                      key={idx}
                      href={url}
                      target="_blank"
                      rel="noopener noreferrer"
                      title={domain}
                      className="relative w-4 h-4 rounded-full bg-white border border-zinc-200 flex items-center justify-center overflow-hidden hover:z-10 hover:scale-125 transition-transform"
                      style={{ zIndex: 10 - idx }}
                    >
                      <img 
                        src={faviconUrl} 
                        alt={domain}
                        className="w-2.5 h-2.5"
                        onError={(e) => {
                          (e.target as HTMLImageElement).style.display = 'none';
                          (e.target as HTMLImageElement).nextElementSibling?.classList.remove('hidden');
                        }}
                      />
                      <span className="hidden text-[7px] font-medium text-zinc-500 uppercase">
                        {domain.charAt(0)}
                      </span>
                    </a>
                  );
                })}
              </div>
              <span className="text-[11px] text-zinc-400">
                {msg.sourceUrls!.length} source{msg.sourceUrls!.length > 1 ? 's' : ''}
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
