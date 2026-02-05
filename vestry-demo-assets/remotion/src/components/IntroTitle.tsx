import { useCurrentFrame, useVideoConfig, interpolate, Easing, spring } from 'remotion';

interface IntroTitleProps {
  delay?: number;
}

/**
 * OpenAI-style Intro Title
 * 1. "Introducing" types in (Centered)
 * 2. "Vestry" fades in from right, whole group re-centers
 */
export const IntroTitle: React.FC<IntroTitleProps> = ({ delay = 0 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  
  const adjustedFrame = frame - delay;
  
  // Text content
  const prefix = "Introducing";
  const brand = "Vestry";
  
  // Timing
  const prefixStart = 0;
  const prefixDuration = fps * 1.2; // "Introducing" types
  
  const pauseDuration = fps * 0.4; // Pause
  const brandStart = prefixStart + prefixDuration + pauseDuration;
  const brandDuration = fps * 1.2; // Reveal duration
  
  // 1. Introducing: Typewriter
  const prefixProgress = interpolate(
    adjustedFrame,
    [prefixStart, prefixStart + prefixDuration],
    [0, 1],
    { 
      easing: Easing.bezier(0.25, 0.1, 0.25, 1),
      extrapolateLeft: 'clamp', 
      extrapolateRight: 'clamp' 
    }
  );
  const prefixChars = Math.round(prefixProgress * prefix.length);
  
  // 2. Vestry reveal progress
  const brandProgress = interpolate(
    adjustedFrame,
    [brandStart, brandStart + brandDuration],
    [0, 1],
    {
      easing: Easing.bezier(0.22, 1, 0.36, 1),
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp'
    }
  );

  // Gap animation
  const gapWidth = interpolate(brandProgress, [0, 1], [0, 36]);
  
  // Vestry opacity (fast fade in)
  const brandOpacity = interpolate(brandProgress, [0, 0.4], [0, 1], {
    extrapolateRight: 'clamp'
  });
  
  // Vestry slide from right
  const brandTranslateX = interpolate(brandProgress, [0, 1], [40, 0]);
  
  // Container offset to re-center (moves left as Vestry appears)
  // Vestry is ~160px wide, so container needs to shift left by half
  const containerOffset = interpolate(brandProgress, [0, 1], [0, -98]);
  
  // Exit animation: small left shift at 2.2s with spring
  const exitStartFrame = Math.round(fps * 2.2);
  const exitSpring = adjustedFrame >= exitStartFrame
    ? spring({
        frame: adjustedFrame - exitStartFrame,
        fps,
        config: { damping: 20, stiffness: 150, mass: 0.8 },
      })
    : 0;
  const exitOffset = interpolate(exitSpring, [0, 1], [0, -30]); // Small left shift

  return (
    <div style={{ 
      width: '100%',
      display: 'flex',
      justifyContent: 'center',
      alignItems: 'baseline',
      transform: `translateX(${containerOffset + exitOffset}px)`, // Re-center + exit shift
    }}>
      {/* Introducing */}
      <span style={{ 
        fontFamily: 'Inter, system-ui, sans-serif', 
        fontWeight: 600, 
        letterSpacing: '-0.04em',
        fontSize: 100,
        lineHeight: 1,
        color: '#000',
        whiteSpace: 'nowrap',
      }}>
        {prefix.slice(0, prefixChars)}
      </span>
      
      {/* Dynamic Gap */}
      <span style={{ width: gapWidth, display: 'inline-block' }} />
      
      {/* Vestry - Simple fade + slide */}
      <span style={{ 
        fontFamily: '"UnifrakturMaguntia", cursive', 
        fontWeight: 400,
        fontSize: 100,
        lineHeight: 1,
        color: '#000',
        whiteSpace: 'nowrap',
        opacity: brandOpacity,
        transform: `translateX(${brandTranslateX}px)`,
      }}>
        {brand}
      </span>
    </div>
  );
};
