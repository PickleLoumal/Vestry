import { useCurrentFrame, useVideoConfig, interpolate, spring, Easing } from 'remotion';

interface InputExpandProps {
  delay?: number;
  query?: string;
  /** Duration of this scene in seconds (used for slide-down timing) */
  sceneDuration?: number;
  /** If true, starts at bottom position (for Scene 4 persistence) */
  startAtBottom?: boolean;
  /** If provided, fades out at this frame */
  fadeOutAtFrame?: number;
}

/**
 * ChatGPT-style Input Box Expansion Animation
 * 
 * Layout modes with smooth transition:
 * - Single line: [+] [text...] [mic] [send]
 * - Multi-line:  [text area above]
 *                [+]         [mic] [send]
 */
export const InputExpand: React.FC<InputExpandProps> = ({ 
  delay = 0,
  query = "Based on my financial condition, should I buy a new apple vision pro? Consider my current savings rate, runway, and market conditions.",
  sceneDuration = 6,
  startAtBottom = false,
  fadeOutAtFrame,
}) => {
  const frame = useCurrentFrame();
  const { fps, height: videoHeight } = useVideoConfig();
  
  const adjustedFrame = frame - delay;
  
  // Phase 1: Width expansion (0 - 0.8s)
  const expansionDuration = fps * 0.8;
  const expansionProgress = interpolate(
    adjustedFrame,
    [0, expansionDuration],
    [0, 1],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.bezier(0.16, 1, 0.3, 1) }
  );
  
  const width = interpolate(expansionProgress, [0, 1], [60, 700]);
  const borderRadius = interpolate(expansionProgress, [0, 1], [30, 26]);
  
  // Phase 2: Icons pop in
  const iconPopProgress = spring({
    frame: adjustedFrame - fps * 0.2,
    fps,
    config: { damping: 15, stiffness: 120 },
  });
  
  // Phase 3: Cursor blink
  const cursorStartFrame = fps * 0.6;
  const cursorVisible = adjustedFrame >= cursorStartFrame && 
    Math.floor((adjustedFrame - cursorStartFrame) / (fps * 0.5)) % 2 === 0;
  
  // Phase 4: Variable Speed Typing
  const typewriterStartFrame = fps * 1.0;
  const typingDuration = fps * 3.5;
  
  const rawTypingProgress = interpolate(
    adjustedFrame,
    [typewriterStartFrame, typewriterStartFrame + typingDuration],
    [0, 1],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }
  );
  
  const easedTypingProgress = Easing.inOut(Easing.poly(2))(rawTypingProgress);
  
  const effectiveMaxChars = query.length;
  const typedChars = Math.floor(easedTypingProgress * effectiveMaxChars);
  
  const displayedText = query.slice(0, typedChars);
  const isTyping = typedChars > 0 && typedChars < effectiveMaxChars;
  const showCursor = cursorVisible || isTyping;
  const hasText = typedChars > 0;
  
  // Phase 5: Layout mode detection & transition
  const charsPerLine = 60;
  const currentLines = Math.max(1, Math.ceil(displayedText.length / charsPerLine));
  const isMultiLine = currentLines > 1;
  
  // Calculate which frame the transition should happen
  const transitionFrame = typewriterStartFrame + (charsPerLine / effectiveMaxChars) * typingDuration;
  
  // Use spring for natural layout transition
  const layoutSpring = spring({
    frame: isMultiLine ? adjustedFrame - transitionFrame : -100, // Only trigger when multi-line
    fps,
    config: { damping: 20, stiffness: 150, mass: 0.8 },
  });
  
  const layoutProgress = isMultiLine ? layoutSpring : 0;
  
  // Height calculation - tighter spacing
  const singleLineHeight = 56;
  const lineHeight = 26;
  const textPaddingTopVal = 14;
  const buttonRowHeight = 44; // 32px button + 12px bottom padding
  const textToButtonGap = 8;
  
  // Fixed 2-line height for multi-line mode
  const textAreaHeight = textPaddingTopVal + (2 * lineHeight);
  const multiLineHeight = textAreaHeight + textToButtonGap + buttonRowHeight;
  
  const height = interpolate(layoutProgress, [0, 1], [singleLineHeight, multiLineHeight]);
  
  // Button positions (animated with spring)
  const plusButtonLeft = 12;
  const plusButtonTopSingle = (singleLineHeight - 32) / 2; // Centered vertically
  const plusButtonTopMulti = height - 12 - 32; // Bottom with padding
  const plusButtonTop = interpolate(layoutProgress, [0, 1], [plusButtonTopSingle, plusButtonTopMulti]);
  
  // Right buttons: move from right-center to bottom-right
  const rightButtonsRight = 12;
  const rightButtonsTopSingle = (singleLineHeight - 32) / 2;
  const rightButtonsTopMulti = height - 12 - 32;
  const rightButtonsTop = interpolate(layoutProgress, [0, 1], [rightButtonsTopSingle, rightButtonsTopMulti]);
  
  // Text area padding (animated with spring)
  // Multi-line: align text with + icon (left) and send icon (right)
  // + button: left 12px, icon 20px centered in 32px → icon left edge at 12 + 6 = 18px
  // Send button: right 12px, icon 14px centered in 32px → icon right edge at 12 + 9 = 21px
  const textPaddingLeft = interpolate(layoutProgress, [0, 1], [56, 18]);
  const textPaddingRight = interpolate(layoutProgress, [0, 1], [100, 21]);
  const textPaddingTop = textPaddingTopVal;
  const textPaddingBottom = interpolate(layoutProgress, [0, 1], [14, buttonRowHeight + textToButtonGap]); // Space for bottom buttons in multi line
  
  // Phase 6: Send button visibility
  const sendButtonOpacityIn = interpolate(
    rawTypingProgress,
    [0, 0.02],
    [0, 1],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }
  );
  
  // Phase 7: Send button press animation
  const typingEndFrame = typewriterStartFrame + typingDuration;
  const pressStartFrame = typingEndFrame + fps * 0.3;
  const pressDuration = fps * 0.15; // Quick press down
  const pressHoldDuration = fps * 0.1; // Hold at pressed state
  const pressReleaseDuration = fps * 0.1; // Release
  
  // Press down animation
  const pressDownProgress = interpolate(
    adjustedFrame,
    [pressStartFrame, pressStartFrame + pressDuration],
    [0, 1],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.quad) }
  );
  
  // Release animation (after hold)
  const releaseStartFrame = pressStartFrame + pressDuration + pressHoldDuration;
  const releaseProgress = interpolate(
    adjustedFrame,
    [releaseStartFrame, releaseStartFrame + pressReleaseDuration],
    [0, 1],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.quad) }
  );
  
  // Combined press effect: scale down then back up
  const pressScale = adjustedFrame < releaseStartFrame
    ? interpolate(pressDownProgress, [0, 1], [1, 0.85])
    : interpolate(releaseProgress, [0, 1], [0.85, 1]);
  
  // Slight downward movement during press
  const pressTranslateY = adjustedFrame < releaseStartFrame
    ? interpolate(pressDownProgress, [0, 1], [0, 2])
    : interpolate(releaseProgress, [0, 1], [2, 0]);
  
  const isPressing = adjustedFrame >= pressStartFrame;
  
  // Phase 8: Slide to bottom after send (using spring for natural feel)
  const slideStartFrame = releaseStartFrame + pressReleaseDuration + fps * 0.3;
  
  // Calculate vertical position
  // Center position: 0 (default), Bottom position: offset from center to bottom
  const bottomOffset = videoHeight / 2 - 100 - height / 2; // 100px from bottom edge
  
  // Use spring for smooth, natural slide animation
  const verticalOffset = startAtBottom ? bottomOffset : spring({
    frame: adjustedFrame - slideStartFrame,
    fps,
    from: 0,
    to: bottomOffset,
    config: { damping: 20, stiffness: 80, mass: 0.8 },
  });
  
  // Fade out for scene end (optional)
  const containerOpacity = fadeOutAtFrame 
    ? interpolate(frame, [fadeOutAtFrame - fps * 0.3, fadeOutAtFrame], [1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' })
    : 1;

  // Icons
  const PlusIcon = () => (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
      <path d="M12 5V19M5 12H19" stroke="#18181b" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
    </svg>
  );
  
  const MicIcon = () => (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
      <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" stroke="#18181b" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
      <path d="M19 10v2a7 7 0 0 1-14 0v-2" stroke="#18181b" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
      <line x1="12" y1="19" x2="12" y2="23" stroke="#18181b" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
      <line x1="8" y1="23" x2="16" y2="23" stroke="#18181b" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"/>
    </svg>
  );
  
  const AudioWaveIcon = () => (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
      <path d="M12 3V21" stroke="#18181b" strokeWidth="2" strokeLinecap="round"/>
      <path d="M7 6V18" stroke="#18181b" strokeWidth="2" strokeLinecap="round"/>
      <path d="M17 6V18" stroke="#18181b" strokeWidth="2" strokeLinecap="round"/>
      <path d="M2 9V15" stroke="#18181b" strokeWidth="2" strokeLinecap="round"/>
      <path d="M22 9V15" stroke="#18181b" strokeWidth="2" strokeLinecap="round"/>
    </svg>
  );
  
  const SendIcon = ({ color = '#ffffff' }: { color?: string }) => (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none">
      <path d="M12 19V5M5 12l7-7 7 7" stroke={color} strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"/>
    </svg>
  );

  return (
    <>
      {/* Input Box Container */}
      <div
        style={{
          width,
          height,
          borderRadius,
          border: '1px solid rgba(0,0,0,0.08)',
          background: 'white',
          position: 'relative',
          boxShadow: '0 4px 24px rgba(0,0,0,0.06)',
          opacity: containerOpacity,
          overflow: 'hidden',
          transform: `translateY(${verticalOffset}px)`,
        }}
      >
        {/* Text Area - Absolute positioned with animated padding */}
        <div
          style={{
            position: 'absolute',
            top: 0,
            left: 0,
            right: 0,
            bottom: 0,
            paddingTop: textPaddingTop,
            paddingBottom: textPaddingBottom,
            paddingLeft: textPaddingLeft,
            paddingRight: textPaddingRight,
            boxSizing: 'border-box',
          }}
        >
          {/* Placeholder text */}
          <span
            style={{
              color: '#a1a1aa',
              fontSize: 17,
              fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, sans-serif',
              lineHeight: '26px',
              fontWeight: 400,
              position: 'absolute',
              opacity: hasText ? 0 : 1,
              transform: `translateY(${interpolate(layoutProgress, [0, 1], [(singleLineHeight - lineHeight - 2 * textPaddingTop) / 2, 0])}px)`,
            }}
          >
            Ask your money anything
          </span>
          
          {/* Typed text */}
          <span
            style={{
              color: '#18181b',
              fontSize: 17,
              fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, sans-serif',
              lineHeight: '26px',
              whiteSpace: layoutProgress < 0.5 ? 'nowrap' : 'pre-wrap',
              wordBreak: 'break-word',
              fontWeight: 400,
              display: 'block',
              overflow: 'hidden',
              // Spring animation for vertical text position
              // Single line: centered (translateY moves text down to center)
              // Multi line: top aligned (translateY = 0)
              transform: `translateY(${interpolate(layoutProgress, [0, 1], [(singleLineHeight - lineHeight - 2 * textPaddingTop) / 2, 0])}px)`,
            }}
          >
            {displayedText}
            {showCursor && (
              <span
                style={{
                  display: 'inline-block',
                  width: 2,
                  height: 20,
                  background: '#18181b',
                  marginLeft: 1,
                  verticalAlign: 'text-bottom',
                  borderRadius: 1,
                }}
              />
            )}
          </span>
        </div>

        {/* + Button - Animated position */}
        <div
          style={{
            position: 'absolute',
            left: plusButtonLeft,
            top: plusButtonTop,
            width: 32,
            height: 32,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            transform: `scale(${iconPopProgress})`,
            opacity: 0.6,
          }}
        >
          <PlusIcon />
        </div>

        {/* Right Actions - Animated position */}
        <div 
          style={{ 
            position: 'absolute',
            right: rightButtonsRight,
            top: rightButtonsTop,
            display: 'flex', 
            gap: 8, 
            alignItems: 'center',
          }}
        >
          {/* Mic Icon */}
          <div
            style={{
              width: 32,
              height: 32,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              transform: `scale(${iconPopProgress})`,
              opacity: 0.6,
            }}
          >
            <MicIcon />
          </div>

          {/* Audio Wave / Send Button Container */}
          <div style={{ position: 'relative', width: 32, height: 32 }}>
            {/* Audio Wave (when empty) */}
            <div
              style={{
                position: 'absolute',
                inset: 0,
                borderRadius: 16,
                background: '#f4f4f5',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                transform: `scale(${iconPopProgress})`,
                opacity: hasText ? 0 : 1,
              }}
            >
              <AudioWaveIcon />
            </div>
            
            {/* Send Button (when has text) - with press animation */}
            <div
              style={{
                position: 'absolute',
                inset: 0,
                borderRadius: 16,
                background: '#18181b',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                transform: `scale(${iconPopProgress * pressScale}) translateY(${pressTranslateY}px)`,
                opacity: sendButtonOpacityIn,
              }}
            >
              <SendIcon />
            </div>
          </div>
        </div>
      </div>
    </>
  );
};
