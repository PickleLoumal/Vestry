import { useState, useEffect } from 'react';
import type { ChatMessage, ThinkingTimelineEvent } from './types';
import { ApprovalCard } from './ApprovalCard';
import { Markdown } from '@/components/widgets/Markdown';
import { ThinkingBlock } from './ThinkingBlock';

interface TranscriptRowProps {
  msg: ChatMessage;
  /** Called when user clicks the Verify button */
  onVerify?: (msg: ChatMessage) => void;
  onApprovalDecision?: (messageId: number, proposalId: string, approved: boolean) => Promise<void> | void;
}

export const TranscriptRow = ({ msg, onVerify, onApprovalDecision }: TranscriptRowProps) => {
  // Staggered reveal: after verificationMap arrives, delay one frame then reveal
  const [revealed, setRevealed] = useState(false);

  useEffect(() => {
    if (msg.verificationMap) {
      // Double rAF: allow DOM to mount <mark> elements, then trigger CSS transition
      requestAnimationFrame(() => {
        requestAnimationFrame(() => setRevealed(true));
      });
    } else {
      setRevealed(false);
    }
  }, [msg.verificationMap]);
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
    const thinkingSteps = (msg.thinkingSteps ?? []) as import('@/shared/api/streaming').LogChunk[];

    const hasStreamingContent = !!msg.streamingMarkdown;
    
    return (
      <div className="py-1">
        <ThinkingBlock 
          steps={thinkingSteps}
          startTime={msg.thinkingStartTime ?? Date.now()}
          isComplete={false}
          placeholderText={hasStreamingContent ? undefined : (msg.content || 'Initiating analysis…')}
          reasoningText={msg.reasoningText}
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
  const sourceUrls =
    msg.sourceUrls && msg.sourceUrls.length > 0
      ? msg.sourceUrls
      : (msg.sources ?? []).map((source) => source.url);
  const hasSourceUrls = sourceUrls.length > 0;

  // Markdown response
  return (
    <div className="py-1">
      {/* Thinking Block - OpenAI style, above content */}
      {hasThinkingSteps && (
        <div className="mb-6">
          <ThinkingBlock 
            steps={msg.thinkingSteps! as import('@/shared/api/streaming').LogChunk[]}
            startTime={msg.thinkingStartTime ?? Date.now()}
            isComplete={true}
            reasoningText={msg.reasoningText}
          />
        </div>
      )}
      
      <div className="max-w-5xl">
        <Markdown
          content={messageBody}
          formulas={msg.formulas}
          references={msg.references}
          verifiedClaims={msg.verificationMap?.claims}
          claimsRevealed={revealed}
        />
      </div>

      {msg.approvals && msg.approvals.length > 0 && (
        <div className="mt-4 space-y-3 max-w-3xl">
          {msg.approvals.map((approval) => (
            <ApprovalCard
              key={approval.proposal_id}
              approval={approval}
              onDecision={
                onApprovalDecision
                  ? async (proposalId, approved) => onApprovalDecision(msg.id, proposalId, approved)
                  : undefined
              }
            />
          ))}
        </div>
      )}

      {/* Footer: Verify Button + Source Stack */}
      {!msg.isLoading && msg.markdown && onVerify && (
        <div className="mt-4">
          <button
            onClick={() => onVerify(msg)}
            disabled={msg.isVerifying}
            className="group flex items-center gap-1.5 text-[11px] text-zinc-400 hover:text-zinc-600 transition-colors duration-200 disabled:opacity-50"
          >
            {msg.isVerifying ? (
              <>
                <span className="inline-block w-1.5 h-1.5 rounded-full bg-zinc-400 animate-pulse" />
                <span>Verifying…</span>
              </>
            ) : msg.verificationMap ? (
              <>
                <svg className="w-3 h-3" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                </svg>
                <span>{msg.verificationMap.total_verified}/{msg.verificationMap.total_numbers_found} verified</span>
              </>
            ) : (
              <span className="group-hover:underline underline-offset-2">Verify numbers</span>
            )}
          </button>
        </div>
      )}

      {/* Footer: Source Stack */}
      {hasSourceUrls && (
        <div className="mt-8 flex items-center gap-4">
          <div className="flex items-center gap-2">
            <div className="flex items-center -space-x-1.5">
              {sourceUrls.slice(0, 5).map((url, idx) => {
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
              {sourceUrls.length} source{sourceUrls.length > 1 ? 's' : ''}
            </span>
          </div>
        </div>
      )}
    </div>
  );
};
