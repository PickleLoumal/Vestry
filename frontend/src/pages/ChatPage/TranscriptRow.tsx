import { CheckIcon, ShieldCheckIcon } from '@/components/ui/Icons';
import type { ChatMessage } from './types';
import type { LogChunk } from '@/shared/api/streaming';
import { LayoutRenderer } from '@/components/widgets';
import { SimulationMatrixCard } from '@/components/contracts/SimulationMatrixCard';
import { ThinkingBlock } from './ThinkingBlock';

interface TranscriptRowProps {
  msg: ChatMessage;
}

export const TranscriptRow = ({ msg }: TranscriptRowProps) => {
  const isUser = msg.role === 'user';
  
  // User message - Clean minimal style
  if (isUser) {
    return (
      <div className="py-1">
        <div className="text-[16px] font-normal leading-relaxed text-zinc-900 whitespace-pre-wrap max-w-4xl">
          {msg.content}
        </div>
      </div>
    );
  }

  // System/Loading message - Only thinking block, no content yet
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
    
    return (
      <div className="py-1">
        <ThinkingBlock 
          steps={thinkingSteps}
          startTime={msg.thinkingStartTime ?? Date.now()}
          isComplete={false}
          placeholderText={msg.content || 'Initiating analysis…'}
        />
      </div>
    );
  }

  // Check if we have thinking steps to display (OpenAI style - above content)
  const hasThinkingSteps = msg.thinkingSteps && msg.thinkingSteps.length > 0;

  // Contract Response - render using specialized contract cards
  if (msg.contractResponse && msg.responseType === 'simulation_matrix') {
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
          <SimulationMatrixCard {...msg.contractResponse} />
        </div>
        {msg.verified && (
          <div className="mt-10 flex items-center gap-3 group cursor-pointer w-fit opacity-30 hover:opacity-100 transition-all duration-500">
            <div className="w-5 h-5 rounded-full border border-zinc-200 flex items-center justify-center bg-white group-hover:bg-emerald-50 group-hover:border-emerald-100 transition-colors">
              <CheckIcon className="w-3 h-3 text-zinc-400 group-hover:text-emerald-600 transition-colors" strokeWidth={2} />
            </div>
            <span className="text-[11px] font-medium text-zinc-500 group-hover:text-zinc-600">
              Verified by Guardian Protocol
            </span>
          </div>
        )}
      </div>
    );
  }

  // SDUI Widget Response - render using LayoutRenderer
  if (msg.sduiResponse?.layout) {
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

        
        {/* SDUI Content */}
        {msg.sduiResponse.health_warning && (
          <div className="mb-8 p-5 bg-amber-50/30 border border-amber-100/30 text-amber-900 text-[11px] font-medium rounded-sm flex items-start gap-3">
            <ShieldCheckIcon className="w-3.5 h-3.5 shrink-0 mt-0.5 text-amber-600" />
            <p className="leading-relaxed">{msg.sduiResponse.health_warning}</p>
          </div>
        )}
        <div className="max-w-5xl">
          <LayoutRenderer layout={msg.sduiResponse.layout} />
        </div>
        {msg.verified && (
          <div className="mt-10 flex items-center gap-3 group cursor-pointer w-fit opacity-30 hover:opacity-100 transition-all duration-500">
            <div className="w-5 h-5 rounded-full border border-zinc-200 flex items-center justify-center bg-white group-hover:bg-emerald-50 group-hover:border-emerald-100 transition-colors">
              <CheckIcon className="w-3 h-3 text-zinc-400 group-hover:text-emerald-600 transition-colors" strokeWidth={2} />
            </div>
            <span className="text-[11px] font-medium text-zinc-500 group-hover:text-zinc-600">
              Verified by Guardian Protocol
            </span>
          </div>
        )}
      </div>
    );
  }

  // Simple text message (fallback)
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
      
      <div className="text-[16px] font-normal leading-relaxed text-zinc-900 whitespace-pre-wrap max-w-4xl">
        {msg.content}
      </div>
      {msg.verified && (
        <div className="mt-10 flex items-center gap-3 group cursor-pointer w-fit opacity-30 hover:opacity-100 transition-all duration-500">
          <div className="w-5 h-5 rounded-full border border-zinc-200 flex items-center justify-center bg-white group-hover:bg-emerald-50 group-hover:border-emerald-100 transition-colors">
            <CheckIcon className="w-3 h-3 text-zinc-400 group-hover:text-emerald-600 transition-colors" strokeWidth={2} />
          </div>
          <span className="text-[11px] font-medium text-zinc-500 group-hover:text-zinc-600">
            Verified by Guardian Protocol
          </span>
        </div>
      )}
    </div>
  );
};
