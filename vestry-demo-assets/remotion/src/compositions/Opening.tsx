import { AbsoluteFill, Series, useVideoConfig, useCurrentFrame, interpolate } from 'remotion';
import { IntroTitle } from '../components/IntroTitle';
import { Tagline } from '../components/Tagline';
import { InputExpand } from '../components/InputExpand';
import { ThinkingChain } from '../components/ThinkingChain';
import { useFonts } from '../components/Fonts';

/**
 * Opening Composition (OpenAI Style)
 * Scene 1: "Introducing Vestry" (Typewriter)
 * Scene 2: "Your AI-powered financial advisor" (Typewriter, separate scene)
 * Scene 3: Input Box Expansion
 * Scene 4: Thinking Chain (Scrolling log)
 * 
 * Special: Input box persists from Scene 3 through Scene 4, sliding to bottom after typing
 */
export const Opening: React.FC = () => {
  const { fps } = useVideoConfig();
  const frame = useCurrentFrame();
  useFonts();

  // Scene timing calculations
  const scene1Duration = Math.round(fps * 2.36);
  const scene2Duration = Math.round(fps * 3.5);
  const scene3Duration = fps * 6;
  const scene4Duration = fps * 14;
  
  const scene3Start = scene1Duration + scene2Duration;
  const scene4Start = scene3Start + scene3Duration;
  const scene4End = scene4Start + scene4Duration;
  
  // Input box visibility: starts at Scene 3, ends at Scene 4
  const inputBoxVisible = frame >= scene3Start && frame < scene4End;
  
  // Fade out near the end of Scene 4
  const inputFadeOutStart = scene4End - fps * 0.5;

  return (
    <AbsoluteFill style={{ background: '#ffffff' }}>
      <Series>
        {/* Scene 1: Introducing Vestry */}
        <Series.Sequence durationInFrames={scene1Duration}>
          <AbsoluteFill style={{ justifyContent: 'center', alignItems: 'center' }}>
            <IntroTitle />
          </AbsoluteFill>
        </Series.Sequence>

        {/* Scene 2: Slogan */}
        <Series.Sequence durationInFrames={scene2Duration}>
          <Tagline delay={0} />
        </Series.Sequence>

        {/* Scene 3: Empty (input box is now a separate layer) */}
        <Series.Sequence durationInFrames={scene3Duration}>
          <AbsoluteFill style={{ background: '#ffffff' }} />
        </Series.Sequence>

        {/* Scene 4: Multi-agent reasoning */}
        <Series.Sequence durationInFrames={scene4Duration}>
          <AbsoluteFill style={{ background: '#ffffff' }}>
            <ThinkingChain delay={0} />
          </AbsoluteFill>
        </Series.Sequence>
      </Series>
      
      {/* Persistent Input Box Layer (spans Scene 3 + Scene 4) */}
      {inputBoxVisible && (
        <AbsoluteFill 
          style={{ 
            justifyContent: 'center', 
            alignItems: 'center',
            pointerEvents: 'none',
            zIndex: 100,
          }}
        >
          <InputExpand 
            delay={scene3Start}
            query="Based on my financial condition, should I buy a new apple vision pro? Consider my current savings rate, runway, and market conditions."
            sceneDuration={6}
            fadeOutAtFrame={inputFadeOutStart}
          />
        </AbsoluteFill>
      )}
    </AbsoluteFill>
  );
};
