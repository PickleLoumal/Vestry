import { useCurrentFrame, useVideoConfig, interpolate, spring, Easing } from 'remotion';

interface TaglineProps {
  delay?: number;
  line1?: string;
  line2?: string;
}

/**
 * Tagline Animation - Two Lines
 * Line 1: Spring slide in from right
 * Line 2: Fades in below, then typewriter with curved speed
 * 
 * All animations driven by frame - NO CSS transitions
 */
export const Tagline: React.FC<TaglineProps> = ({ 
  delay = 0,
  line1 = "Your Multi-agent Financial Advisor",
  line2 = "Based on your own Ledger"
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  
  const adjustedFrame = frame - delay;
  
  // Constants
  const CHAR_FRAMES = 3;
  const LINE_HEIGHT = 90;
  
  // Line 1: Spring slide in from right
  const line1SlideProgress = spring({
    frame: adjustedFrame,
    fps,
    config: { damping: 20, stiffness: 100, mass: 0.8 },
  });
  
  const line1X = interpolate(line1SlideProgress, [0, 1], [200, 0]);
  const line1Opacity = interpolate(line1SlideProgress, [0, 0.3], [0, 1], { extrapolateRight: 'clamp' });
  
  // Timing - Line 2 starts at ~0.65s into scene (4.15s in video, scene starts at 3.5s)
  const transitionStartFrame = Math.round(fps * 0.65);
  
  // Line 1 Y position: spring up faster
  const line1MoveUpSpring = adjustedFrame >= transitionStartFrame
    ? spring({
        frame: adjustedFrame - transitionStartFrame,
        fps,
        config: { damping: 25, stiffness: 200, mass: 0.6 }, // Fast spring
      })
    : 0;
  
  const line1Y = interpolate(line1MoveUpSpring, [0, 1], [LINE_HEIGHT / 2, 0]);
  
  // Line 2 - appears directly at fixed position (no slide animation)
  const line2Y = LINE_HEIGHT;
  
  // Line 2 opacity - appears when transition starts
  const line2Opacity = adjustedFrame >= transitionStartFrame ? 1 : 0;
  
  // Line 2 typewriter - starts when line 1 moves up (same time as transition)
  const line2TypeStartFrame = transitionStartFrame;
  
  // "Based on your own" = 18 chars, then pause, then " Ledger" = 7 chars
  const PAUSE_AFTER_CHAR = 18; // After "own"
  const PAUSE_DURATION = Math.round(fps * 0.4); // 0.8 second pause
  
  // Calculate frames per character with curved speed
  // "own" last two letters ("wn") slow down: w=6, n=10
  const getFramesForChar = (charIndex: number, totalChars: number): number => {
    // "w" is at index 16, "n" is at index 17
    if (charIndex === 16) return 6;  // "w" slower
    if (charIndex === 17) return 10; // "n" slowest before pause
    
    const progress = charIndex / (totalChars - 1);
    const easedProgress = progress * progress * progress;
    return 3 + easedProgress * 5; // 3 at start, 8 at end
  };
  
  // Pre-calculate cumulative frames for each character position (with pause)
  const getCumulativeFrames = (targetChars: number): number => {
    let total = 0;
    for (let i = 0; i < targetChars; i++) {
      total += getFramesForChar(i, line2.length);
      // Add pause after "own"
      if (i === PAUSE_AFTER_CHAR - 1) {
        total += PAUSE_DURATION;
      }
    }
    return total;
  };
  
  // Find how many chars to show based on elapsed frames
  const line2ElapsedFrames = Math.max(0, adjustedFrame - line2TypeStartFrame);
  
  let line2CharsShown = 0;
  for (let i = 1; i <= line2.length; i++) {
    if (getCumulativeFrames(i) <= line2ElapsedFrames) {
      line2CharsShown = i;
    } else {
      break;
    }
  }
  
  const displayedLine2 = line2.slice(0, line2CharsShown);

  // Common text style
  const textStyle: React.CSSProperties = {
    fontFamily: 'Inter, system-ui, sans-serif',
    fontSize: 72,
    fontWeight: 600,
    color: '#000',
    letterSpacing: '-0.04em',
    textAlign: 'center',
    lineHeight: 1.1,
    position: 'absolute',
    left: 0,
    right: 0,
  };

  return (
    <div
      style={{
        width: '100%',
        height: '100%',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        position: 'relative',
      }}
    >
      {/* Container for both lines - centered */}
      <div
        style={{
          position: 'relative',
          width: '100%',
          maxWidth: 1400,
          height: LINE_HEIGHT * 2,
        }}
      >
        {/* Line 1 - Spring slide from right */}
        <div
          style={{
            ...textStyle,
            top: line1Y,
            transform: `translateX(${line1X}px)`,
            opacity: line1Opacity,
          }}
        >
          {line1}
        </div>
        
        {/* Line 2 - Typewriter with curved speed */}
        <div
          style={{
            ...textStyle,
            top: line2Y,
            opacity: line2Opacity,
          }}
        >
          {displayedLine2}
        </div>
      </div>
    </div>
  );
};
