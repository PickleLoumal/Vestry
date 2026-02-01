import { useState, useEffect, useMemo } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { ChevronRightIcon } from '@/components/ui/Icons';
import { TextShimmer } from '@/components/core/text-shimmer';
import type { LogChunk } from '@/shared/api/streaming';

/**
 * Agent colors - low saturation/softer look
 */
const AGENT_COLORS: Record<string, string> = {
  orchestrator: 'bg-violet-400/90',
  scout: 'bg-blue-400/90',
  quant: 'bg-emerald-400/90',
  guardian: 'bg-amber-400/90',
  strategist: 'bg-zinc-400/90',
};

interface ThinkingBlockProps {
  steps: LogChunk[];
  startTime: number;
  isComplete: boolean;
  placeholderText?: string;
}

export const ThinkingBlock = ({
  steps,
  startTime,
  isComplete,
  placeholderText = 'Initiating analysis…',
}: ThinkingBlockProps) => {
  const [isExpanded, setIsExpanded] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  
  useEffect(() => {
    if (isComplete) {
      const lastStep = steps[steps.length - 1];
      if (lastStep?.elapsed_ms) {
        setElapsed(lastStep.elapsed_ms);
      } else {
        setElapsed(Date.now() - startTime);
      }
      return;
    }
    
    const interval = setInterval(() => {
      setElapsed(Date.now() - startTime);
    }, 100);
    
    return () => clearInterval(interval);
  }, [isComplete, startTime, steps]);
  
  // Group steps by agent for hierarchical display
  const groupedSteps = useMemo(() => {
    const groups: { agent: string; steps: LogChunk[] }[] = [];
    steps.forEach((step) => {
      const lastGroup = groups[groups.length - 1];
      if (lastGroup && lastGroup.agent === step.agent) {
        lastGroup.steps.push(step);
      } else {
        groups.push({ agent: step.agent, steps: [step] });
      }
    });
    return groups;
  }, [steps]);

  const elapsedSeconds = (elapsed / 1000).toFixed(1);
  
  if (steps.length === 0 && !isComplete) {
    return (
      <div className="flex items-center gap-2">
        <TextShimmer className="text-[12px] font-medium text-zinc-500">
          {placeholderText}
        </TextShimmer>
      </div>
    );
  }
  
  return (
    <div className="select-none max-w-prose">
      {/* Header */}
      <button
        onClick={() => setIsExpanded(!isExpanded)}
        className="flex w-full items-center gap-2 text-zinc-500 text-[12px] transition-colors hover:text-zinc-700 group"
      >
        <motion.div
          animate={{ rotate: isExpanded ? 90 : 0 }}
          transition={{ duration: 0.15 }}
        >
          <ChevronRightIcon className="w-3.5 h-3.5" strokeWidth={2} />
        </motion.div>
        {isComplete ? (
          <span className="font-medium">Thought for {elapsedSeconds}s</span>
        ) : (
          <span className="font-medium">
            <TextShimmer as="span" className="inline">Thinking</TextShimmer>
            <span className="text-zinc-500"> for {elapsedSeconds}s</span>
          </span>
        )}
      </button>
      
      {/* Steps Content */}
      <AnimatePresence initial={false}>
        {isExpanded && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2, ease: [0.23, 1, 0.32, 1] }}
            className="overflow-hidden"
          >
            <div className="mt-4 space-y-3">
              {groupedSteps.map((group, groupIndex) => {
                const agentColor = AGENT_COLORS[group.agent] || AGENT_COLORS.orchestrator;
                const agentName = group.agent.charAt(0).toUpperCase() + group.agent.slice(1);
                const isLastGroup = groupIndex === groupedSteps.length - 1;

                return (
                  <motion.div
                    key={`${group.agent}-${groupIndex}`}
                    initial={{ opacity: 0, y: -4 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: groupIndex * 0.05 }}
                  >
                    {/* Agent Row */}
                    <div className="flex items-start gap-3 text-[13px]">
                      {/* Dot + Line column */}
                      <div className="relative flex flex-col items-center w-4 shrink-0 self-stretch">
                        <div className={`w-2.5 h-2.5 rounded-full ${agentColor} shrink-0 mt-[4px]`} />
                        {/* Solid line - starts below dot with gap */}
                        {(group.steps.length > 0 || !isLastGroup) && (
                          <div className="flex-1 w-px bg-zinc-200 mt-1.5 min-h-[8px]" />
                        )}
                      </div>
                      {/* Agent Name */}
                      <div className="font-medium text-zinc-700 leading-normal">
                        {agentName}
                      </div>
                    </div>

                    {/* Steps (Uncolored) */}
                    {group.steps.map((step, stepIndex) => {
                      const isLastStepInGroup = stepIndex === group.steps.length - 1;
                      const isLastStepOverall = isLastGroup && isLastStepInGroup;
                      const isActive = !isComplete && isLastStepOverall;

                      return (
                        <div key={stepIndex} className="flex items-start gap-3 text-[12px] mt-1.5">
                          {/* Dot + Line column */}
                          <div className="relative flex flex-col items-center w-4 shrink-0 self-stretch">
                            <div className={`w-[5px] h-[5px] rounded-full mt-[5px] shrink-0 ${isActive ? 'bg-zinc-400 animate-pulse' : 'bg-zinc-300'}`} />
                            {/* Solid line - only if not last step overall */}
                            {!isLastStepOverall && (
                              <div className="flex-1 w-px bg-zinc-200 mt-1.5 min-h-[6px]" />
                            )}
                          </div>
                          
                          {/* Content */}
                          <div className={`leading-normal ${isActive ? 'text-zinc-600' : 'text-zinc-400'}`}>
                            {isActive ? (
                              <TextShimmer className="inline">{step.action}</TextShimmer>
                            ) : (
                              step.action
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </motion.div>
                );
              })}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
};
