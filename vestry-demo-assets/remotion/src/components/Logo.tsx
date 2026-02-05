import { useCurrentFrame, useVideoConfig, interpolate, spring } from 'remotion';

interface LogoProps {
  delay?: number;
}

/**
 * VESTRY Logo Animation
 * Uses UnifrakturMaguntia (Gothic) font
 * Animation: Scale up + fade in with spring
 */
export const Logo: React.FC<LogoProps> = ({ delay = 0 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  
  const adjustedFrame = frame - delay;
  
  // Scale animation with spring
  const scaleProgress = spring({
    frame: adjustedFrame,
    fps,
    config: { damping: 100, stiffness: 200 },
  });
  const scale = interpolate(scaleProgress, [0, 1], [0.8, 1]);
  
  // Opacity fade in
  const opacity = interpolate(
    adjustedFrame,
    [0, fps * 0.5],
    [0, 1],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }
  );
  
  // Subtle letter spacing animation
  const letterSpacing = interpolate(
    scaleProgress,
    [0, 1],
    [8, -0.5],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }
  );

  return (
    <div
      style={{
        fontFamily: '"UnifrakturMaguntia", cursive',
        fontSize: 72,
        color: '#000',
        letterSpacing,
        lineHeight: 1,
        transform: `scale(${scale})`,
        opacity,
        textAlign: 'center',
      }}
    >
      Vestry
    </div>
  );
};
