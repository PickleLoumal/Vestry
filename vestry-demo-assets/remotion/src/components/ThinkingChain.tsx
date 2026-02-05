import React from 'react';
import { useCurrentFrame, useVideoConfig, interpolate, spring, Img } from 'remotion';

interface ThinkingChainProps {
  delay?: number;
}

// --- Data Definitions ---

const LOG_STEPS = [
  { text: "Starting analysis pipeline", time: 0 },
  { text: "Loaded 3 past interactions", time: 1.5 },
  { text: "Retrieving CFO knowledge for planning", time: 2.0 },
  { text: "Found 4 CFO knowledge entries", time: 2.5, highlight: true },
  { text: "Retrieving relevant tools from knowledge base", time: 3.5 },
  { text: "Found 12 relevant tools", time: 4.0 },
  { text: "Planning data collection strategy", time: 4.2 },
  { text: "Planned 4 tools", time: 4.5, highlight: true },
  { text: "Starting scout_web_search", time: 5.5 },
  { text: "Searching current price of new Apple Vision Pro...", time: 5.8 },
  { text: "Starting quant_deep_scan", time: 6.0 },
  { text: "Running deep financial scan (Standard Profile)", time: 6.2 },
  { text: "Fetching transaction data from Firefly", time: 6.5 },
  { text: "Starting quant_get_cashflow", time: 7.0 },
  { text: "Fetching cash flow (12 months)", time: 7.2 },
  { text: "Cash flow analysis complete", time: 8.0, highlight: true },
  { text: "Completed quant_get_cashflow", time: 8.2 },
  { text: "Analysis complete: Healthy", time: 9.0, highlight: true },
  { text: "Completed quant_deep_scan", time: 9.2 },
  { text: "Found 27 results from 8 sources", time: 10.0, highlight: true },
  { text: "Synthesizing 27 sources", time: 10.2 },
  { text: "Completed scout_web_search", time: 10.5 },
  { text: "Starting quant_simulate_spending", time: 11.5 },
  { text: "Simulating HKD 27,999 expense", time: 11.8 },
  { text: "Simulation complete: Critical", time: 12.5, highlight: true, critical: true },
  { text: "Completed quant_simulate_spending", time: 12.8 },
  { text: "Synthesizing via strategist_simulation_matrix", time: 13.5 },
  { text: "Response ready", time: 14.0 },
];

const INSIGHTS = [
  {
    startTime: 2.5,
    endTime: 4.5,
    type: 'list',
    title: 'CFO Knowledge',
    avatars: [
      "https://upload.wikimedia.org/wikipedia/commons/5/56/Charlie_Munger_%28cropped%29.jpg",
      "https://upload.wikimedia.org/wikipedia/commons/5/5a/Warren_Buffett_with_Fisher_College_of_Business_Student_-_4395161160_%28cropped%29.jpg",
      "https://upload.wikimedia.org/wikipedia/commons/2/2a/Benjamin_Graham_%281894-1976%29_portrait_on_23_March_1950.jpg"
    ],
    items: [
      'Unit Economics: LTV:CAC Ratio',
      'Cash Flow Metrics: Burn Multiple',
      'Unit Economics: CAC',
      'ConvertKit Case Study: 51% Margin',
    ],
    quote: {
      text: "The three most important words in investing are margin of safety.",
      source: "The Intelligent Investor",
    }
  },
  {
    startTime: 4.5,
    endTime: 7.5,
    type: 'plan',
    title: 'Execution Plan',
    items: [
      'scout_web_search',
      'quant_deep_scan',
      'quant_simulate_spending',
      'quant_get_cashflow',
    ],
    note: 'Purchase decision requires deep scan for runway impact.'
  },
  {
    startTime: 7.5,
    endTime: 9.0,
    type: 'metrics',
    title: 'Cash Flow (12mo)',
    metrics: [
      { label: 'Avg Income', value: 'HKD 26.5K', sub: '/mo' },
      { label: 'Avg Expense', value: 'HKD 22.2K', sub: '/mo' },
      { label: 'Avg Net', value: '+4.3K', sub: '/mo' },
    ]
  },
  {
    startTime: 9.0,
    endTime: 10.5,
    type: 'metrics',
    title: 'Financial Health',
    metrics: [
      { label: 'Net Worth', value: 'HKD 80K' },
      { label: 'Runway', value: '3.7', sub: 'months' },
      { label: 'Burn Rate', value: 'HKD 1.9K', sub: '/mo' },
    ]
  },
  {
    startTime: 10.5,
    endTime: 12.0,
    type: 'sources',
    title: 'Market Intelligence',
    count: '27 results',
    sources: [
      'apple.com', 'bloomberg.com', 'finance.yahoo.com',
      'etopia.hk', 'news.futunn.com', 'thestandard.com.hk'
    ]
  },
  {
    startTime: 12.0,
    endTime: 15.0,
    type: 'critical',
    title: 'Simulation Result',
    metrics: [
      { label: 'Runway Impact', value: '3.7 → 2.4', sub: 'months' },
      { label: 'Recommendation', value: 'Reject' },
      { label: 'Concentration', value: '36.6%' },
    ]
  }
];

// --- Components ---

const LogLine: React.FC<{ text: string; highlight?: boolean; critical?: boolean; delay: number; index: number; isActive?: boolean }> = ({ text, highlight, critical, delay, isActive }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  
  const startFrame = delay * fps;
  
  // Fade in animation for new items
  const opacity = interpolate(frame, [startFrame, startFrame + 10], [0, 1], { extrapolateRight: 'clamp' });
  
  // Parsing logic
  const words = text.split(' ');
  const firstWord = words[0];
  const rest = words.slice(1).join(' ');
  const isVerb = firstWord.endsWith('ing') || firstWord.endsWith('ed') || firstWord === 'Found' || firstWord === 'Analysis' || firstWord === 'Response';
  
  // Style for inactive lines (fade out)
  const inactiveOpacity = isActive ? 1 : 0.3;
  
  return (
    <div
      style={{
        opacity: opacity * inactiveOpacity,
        marginBottom: 24,
        fontFamily: 'Inter, system-ui, -apple-system, BlinkMacSystemFont, sans-serif',
        fontSize: 16,
        letterSpacing: '-0.015em',
        color: '#18181b',
        display: 'flex',
        alignItems: 'baseline',
        gap: 12,
        transition: 'opacity 0.3s ease-out',
        height: 24,
      }}
    >
      <div style={{ 
        width: 6, 
        height: 6, 
        borderRadius: 3, 
        background: highlight ? '#18181b' : '#e4e4e7',
        flexShrink: 0,
        transform: 'translateY(-2px)',
        opacity: isActive ? 1 : 0,
        transition: 'opacity 0.2s ease-in-out'
      }} />
      
      <div style={{ display: 'flex', gap: 6, alignItems: 'baseline' }}>
        {isVerb ? (
          <>
            <span style={{ color: '#a1a1aa', fontWeight: 400 }}>{firstWord}</span>
            <span style={{ color: highlight ? '#18181b' : '#52525b', fontWeight: highlight ? 500 : 400 }}>
              {rest}
            </span>
          </>
        ) : (
          <span style={{ color: highlight ? '#18181b' : '#52525b', fontWeight: highlight ? 500 : 400 }}>
            {text}
          </span>
        )}
      </div>
    </div>
  );
};

const InsightPanel: React.FC<{ data: typeof INSIGHTS[0] }> = ({ data }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  
  const startFrame = data.startTime * fps;
  const endFrame = data.endTime * fps;
  
  const enterProgress = spring({
    frame: frame - startFrame,
    fps,
    config: { damping: 20, stiffness: 100 },
  });
  
  const exitProgress = interpolate(frame, [endFrame - 15, endFrame], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const opacity = interpolate(enterProgress, [0, 1], [0, 1]) * (1 - exitProgress);
  const translateX = interpolate(enterProgress, [0, 1], [40, 0]);

  if (frame < startFrame || frame > endFrame + 15) return null;

  return (
    <div
      style={{
        position: 'absolute',
        top: 0,
        left: 0,
        width: '100%',
        opacity,
        transform: `translateX(${translateX}px)`,
        fontFamily: 'Inter, system-ui, -apple-system, BlinkMacSystemFont, sans-serif',
      }}
    >
      <div style={{ 
        fontSize: 13, 
        letterSpacing: '0.05em',
        color: '#a1a1aa', 
        marginBottom: 32, 
        fontWeight: 600,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between'
      }}>
        {data.title}
        {/* @ts-ignore */}
        {data.avatars && (
          <div style={{ display: 'flex', paddingRight: 10 }}>
            {/* @ts-ignore */}
            {data.avatars.map((src, i) => (
              <div 
                key={i}
                style={{
                  width: 28,
                  height: 28,
                  borderRadius: '50%',
                  overflow: 'hidden',
                  border: '2px solid white',
                  marginLeft: -10,
                  position: 'relative',
                  // @ts-ignore
                  zIndex: data.avatars.length - i,
                  backgroundColor: '#e4e4e7'
                }}
              >
                <Img src={src} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
              </div>
            ))}
          </div>
        )}
      </div>

      {data.type === 'list' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
          {data.items?.map((item, i) => (
            <div key={i} style={{ fontSize: 16, color: '#18181b', fontWeight: 500, letterSpacing: '-0.02em' }}>
              {item}
            </div>
          ))}
          
          {/* @ts-ignore */}
          {data.quote && (
            <div style={{ marginTop: 24 }}>
              <div style={{ position: 'relative', display: 'inline-block' }}>
                <div style={{
                  position: 'absolute',
                  left: -4,
                  right: -4,
                  top: 4,
                  bottom: 2,
                  backgroundColor: '#fef08a',
                  zIndex: 0,
                  transform: 'skewX(-10deg)',
                  opacity: 0.8,
                  borderRadius: 2,
                  mixBlendMode: 'multiply',
                }} />
                <div style={{ position: 'relative', zIndex: 1, fontFamily: 'Times New Roman, serif', fontStyle: 'italic', fontSize: 18, color: '#52525b', lineHeight: 1.4 }}>
                  {/* @ts-ignore */}
                  "{data.quote.text}"
                </div>
              </div>
              <div style={{ fontSize: 13, color: '#a1a1aa', marginTop: 8, fontStyle: 'normal', fontFamily: 'Inter, sans-serif' }}>
                {/* @ts-ignore */}
                — {data.quote.source}
              </div>
            </div>
          )}
        </div>
      )}

      {data.type === 'plan' && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 24 }}>
           <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
            {data.items?.map((item, i) => (
              <span key={i} style={{ 
                fontSize: 14, 
                fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
                background: '#f4f4f5',
                padding: '6px 10px',
                borderRadius: 6,
                color: '#18181b',
                letterSpacing: '-0.01em'
              }}>
                {item}
              </span>
            ))}
          </div>
          <div style={{ fontSize: 16, color: '#52525b', lineHeight: 1.6 }}>
            {data.note}
          </div>
        </div>
      )}

      {data.type === 'metrics' && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: 40 }}>
          {data.metrics?.map((m, i) => (
            <div key={i}>
              <div style={{ fontSize: 15, color: '#71717a', marginBottom: 8 }}>{m.label}</div>
              <div style={{ 
                fontSize: 32,
                fontWeight: 600,  
                color: '#18181b', 
                letterSpacing: '-0.03em',
                fontVariantNumeric: 'tabular-nums'
              }}>
                {m.value}
                {m.sub && <span style={{ fontSize: 18, color: '#a1a1aa', marginLeft: 6, fontWeight: 400, letterSpacing: 'normal' }}>{m.sub}</span>}
              </div>
            </div>
          ))}
        </div>
      )}

      {data.type === 'sources' && (
        <div>
          <div style={{ fontSize: 32, fontWeight: 700, color: '#18181b', marginBottom: 32, letterSpacing: '-0.04em' }}>
            {data.count}
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 16 }}>
            {data.sources?.map((s, i) => (
              <span key={i} style={{ fontSize: 16, color: '#52525b' }}>{s}</span>
            ))}
            <span style={{ fontSize: 16, color: '#a1a1aa' }}>+21 more</span>
          </div>
        </div>
      )}

      {data.type === 'critical' && (
        <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: 40 }}>
          {data.metrics?.map((m, i) => (
            <div key={i}>
              <div style={{ fontSize: 15, color: '#71717a', marginBottom: 8 }}>{m.label}</div>
              <div style={{ 
                fontSize: 32, 
                fontWeight: 600,  
                color: '#18181b', 
                letterSpacing: '-0.03em',
                fontVariantNumeric: 'tabular-nums'
              }}>
                {m.value}
                {m.sub && <span style={{ fontSize: 18, color: '#a1a1aa', marginLeft: 6, fontWeight: 400, letterSpacing: 'normal' }}>{m.sub}</span>}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/**
 * ThinkingChain - High-end split screen visualization
 * Left: Log Stream (Narrative) - Center-locked scrolling
 * Right: Insight Panel (Evidence)
 */
export const ThinkingChain: React.FC<ThinkingChainProps> = ({ delay = 0 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const adjustedFrame = Math.max(0, frame - delay);
  const currentTime = adjustedFrame / fps;

  // Find active step index
  const activeStepIndex = LOG_STEPS.findIndex((step, i) => {
    const nextStepTime = LOG_STEPS[i + 1]?.time ?? 999;
    return currentTime >= step.time && currentTime < nextStepTime;
  });
  
  // Default to last step if all completed, or first if none started
  const currentIndex = activeStepIndex === -1 
    ? (currentTime >= LOG_STEPS[LOG_STEPS.length-1].time ? LOG_STEPS.length - 1 : 0)
    : activeStepIndex;

  // Calculate scroll position to keep active item centered
  // Item height = 24px (content) + 24px (margin) = 48px
  const ITEM_HEIGHT = 48;
  const CONTAINER_HEIGHT = 400; // Visible height
  const CENTER_OFFSET = CONTAINER_HEIGHT / 2 - ITEM_HEIGHT / 2;
  
  // Target scroll position: - (index * ITEM_HEIGHT) + CENTER_OFFSET
  const targetTranslateY = -(currentIndex * ITEM_HEIGHT) + CENTER_OFFSET;
  
  // Smooth scroll using spring
  const scrollSpring = spring({
    frame: adjustedFrame,
    fps,
    from: CENTER_OFFSET, // Start centered
    to: targetTranslateY,
    config: { damping: 20, stiffness: 80, mass: 0.8 }
  });

  return (
    <div
      style={{
        width: '100%',
        height: '100%',
        background: '#ffffff',
        fontFamily: 'Inter, system-ui, -apple-system, BlinkMacSystemFont, sans-serif',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        color: '#0a0a0a',
        padding: '0 80px',
        // Leave space for persistent input box at bottom
        paddingBottom: 140,
      }}
    >
      <div style={{ 
        width: '100%', 
        maxWidth: 1600, 
        height: 700, // Reduced to leave room for input
        display: 'grid', 
        gridTemplateColumns: '1fr 0.8fr',
        gap: 160
      }}>
        
        {/* Left Column: Log Stream - Center Locked */}
        <div style={{ 
          position: 'relative', 
          height: CONTAINER_HEIGHT, // Fixed height window
          alignSelf: 'center', // Center vertically in grid cell
          overflow: 'hidden', 
          // Feathered mask: transparent -> black -> black -> transparent
          maskImage: 'linear-gradient(to bottom, transparent 0%, black 20%, black 80%, transparent 100%)',
          WebkitMaskImage: 'linear-gradient(to bottom, transparent 0%, black 20%, black 80%, transparent 100%)'
        }}>
          <div style={{ 
            transform: `translateY(${scrollSpring}px)`,
            willChange: 'transform'
          }}>
            {LOG_STEPS.map((step, i) => {
              const nextStepTime = LOG_STEPS[i + 1]?.time ?? 999;
              const isActive = currentTime >= step.time && currentTime < nextStepTime;

              return (
                <LogLine 
                  key={i} 
                  index={i}
                  text={step.text} 
                  highlight={step.highlight} // @ts-ignore
                  critical={step.critical}
                  delay={step.time} 
                  isActive={isActive}
                />
              );
            })}
          </div>
        </div>

        {/* Right Column: Insights */}
        <div style={{ position: 'relative', paddingTop: 120 }}>
          {INSIGHTS.map((insight, i) => (
            <InsightPanel key={i} data={insight} />
          ))}
        </div>

      </div>
    </div>
  );
};
