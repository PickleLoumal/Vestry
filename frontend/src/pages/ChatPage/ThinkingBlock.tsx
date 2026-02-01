import { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { ChevronRightIcon } from '@/components/ui/Icons';
import { TextShimmer } from '@/components/core/text-shimmer';
import type { LogChunk } from '@/shared/api/streaming';

/**
 * Agent badge colors for visual differentiation
 */
const AGENT_COLORS: Record<string, { bg: string; text: string; dot: string }> = {
  orchestrator: { bg: 'bg-violet-50', text: 'text-violet-700', dot: 'bg-violet-400' },
  scout: { bg: 'bg-blue-50', text: 'text-blue-700', dot: 'bg-blue-400' },
  quant: { bg: 'bg-emerald-50', text: 'text-emerald-700', dot: 'bg-emerald-400' },
  guardian: { bg: 'bg-amber-50', text: 'text-amber-700', dot: 'bg-amber-400' },
  strategist: { bg: 'bg-zinc-100', text: 'text-zinc-700', dot: 'bg-zinc-400' },
};

interface AgentBadgeProps {
  agent: string;
}

const AgentBadge = ({ agent }: AgentBadgeProps) => {
  const colors = AGENT_COLORS[agent] || AGENT_COLORS.orchestrator;
  const displayName = agent.charAt(0).toUpperCase() + agent.slice(1);
  
  return (
    <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-medium ${colors.bg} ${colors.text}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${colors.dot}`} />
      {displayName}
    </span>
  );
};

interface ThinkingBlockProps {
  /** Array of LogChunk steps from the stream */
  steps: LogChunk[];
  /** Timestamp when thinking started (Date.now()) */
  startTime: number;
  /** Whether the thinking process is complete */
  isComplete: boolean;
  /** Initial placeholder text while waiting for first step */
  placeholderText?: string;
}

/**
 * ThinkingBlock - OpenAI-style collapsible thinking chain
 * 
 * Displays a "Thought for Xs" header with the latest step as summary.
 * Can be expanded to show the full list of thinking steps.
 * 
 * @example
 * <ThinkingBlock 
 *   steps={msg.thinkingSteps ?? []}
 *   startTime={msg.thinkingStartTime ?? Date.now()}
 *   isComplete={false}
 * />
 */
export const ThinkingBlock = ({
  steps,
  startTime,
  isComplete,
  placeholderText = 'Initiating analysis…',
}: ThinkingBlockProps) => {
  const [isExpanded, setIsExpanded] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  
  // Update elapsed time every 100ms while thinking
  useEffect(() => {
    if (isComplete) {
      // Use the final elapsed_ms from the last step if available
      const lastStep = steps[steps.length - 1];
      if (lastStep?.elapsed_ms) {
        setElapsed(lastStep.elapsed_ms);
      } else {
        setElapsed(Date.now() - startTime);
      }
      return;
    }
    
    // Live update while not complete
    const interval = setInterval(() => {
      setElapsed(Date.now() - startTime);
    }, 100);
    
    return () => clearInterval(interval);
  }, [isComplete, startTime, steps]);
  
  // Format elapsed time
  const elapsedSeconds = (elapsed / 1000).toFixed(1);
  
  // Get the latest step for summary display
  const latestStep = steps[steps.length - 1];
  
  // Show nothing if no steps yet
  if (steps.length === 0 && !isComplete) {
    return (
      <div className="flex items-center gap-2">
        <TextShimmer className="text-[11px] font-medium">
          {placeholderText}
        </TextShimmer>
      </div>
    );
  }
  
  return (
    <div className="select-none">
      {/* Collapsible Header - Always visible */}
      <button
        onClick={() => setIsExpanded(!isExpanded)}
        className="flex items-center gap-2 text-left group w-full"
      >
        {/* Animated chevron */}
        <motion.div
          animate={{ rotate: isExpanded ? 90 : 0 }}
          transition={{ duration: 0.15 }}
          className="text-zinc-400 group-hover:text-zinc-600 transition-colors"
        >
          <ChevronRightIcon className="w-3.5 h-3.5" strokeWidth={2} />
        </motion.div>
        
        {/* Thinking indicator */}
        <div className="flex items-center gap-1.5 text-zinc-500">
          <span className="text-[11px] font-medium">
            {isComplete ? 'Thought for' : 'Thinking for'} {elapsedSeconds}s
          </span>
        </div>
        
        {/* Latest step summary (when collapsed) */}
        {!isExpanded && latestStep && (
          <span className="text-[11px] text-zinc-400 truncate max-w-[300px] ml-1">
            — {latestStep.action}
          </span>
        )}
      </button>
      
      {/* Expandable Content - Step list */}
      <AnimatePresence initial={false}>
        {isExpanded && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
            className="overflow-hidden"
          >
            <div className="pt-3 pl-5 space-y-2">
              {steps.map((step, i) => (
                <motion.div
                  key={i}
                  initial={{ opacity: 0, x: -10 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ delay: i * 0.03, duration: 0.15 }}
                  className="flex items-center gap-3 text-[11px]"
                >
                  <AgentBadge agent={step.agent} />
                  <span className="text-zinc-600 flex-1 truncate">{step.action}</span>
                  {step.elapsed_ms !== undefined && (
                    <span className="text-zinc-400 tabular-nums shrink-0">
                      {step.elapsed_ms}ms
                    </span>
                  )}
                </motion.div>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
};
