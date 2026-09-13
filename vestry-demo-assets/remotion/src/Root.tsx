import { Composition } from 'remotion';
import { Opening } from './compositions/Opening';
import { VestryLandingVideo } from './compositions/VestryLandingVideo';
import { InputExpand } from './components/InputExpand';
import { ThinkingChain } from './components/ThinkingChain';
import { IntroducingVestry, filmDurationInFrames } from './compositions/IntroducingVestry';

/**
 * Root - All compositions registered here
 *
 * Compositions:
 * - VestryDemo: Full demo video (60fps, 1080p)
 * - Opening: Opening sequence only
 * - InputOnly: Input expansion preview
 * - ThinkingChainOnly: Thinking chain preview
 */

// Video settings
const FPS = 60;
const WIDTH = 1920;
const HEIGHT = 1080;

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition id="IntroducingVestry" component={IntroducingVestry} durationInFrames={filmDurationInFrames} fps={30} width={1920} height={1080}/>
      {/* Full Demo - 26.5 seconds total (3.5 + 3 + 6 + 14) */}
      <Composition
        id="VestryDemo"
        component={Opening}
        durationInFrames={FPS * 26.5}
        fps={FPS}
        width={WIDTH}
        height={HEIGHT}
      />

      {/* Landing video - luxury product release film */}
      <Composition
        id="VestryLandingVideo"
        component={VestryLandingVideo}
        durationInFrames={FPS * 45}
        fps={FPS}
        width={WIDTH}
        height={HEIGHT}
      />

      {/* Opening sequence only */}
      <Composition
        id="Opening"
        component={Opening}
        durationInFrames={FPS * 26.5}
        fps={FPS}
        width={WIDTH}
        height={HEIGHT}
      />

      {/* Preview: Input expansion only */}
      <Composition
        id="InputOnly"
        component={() => (
          <div
            style={{
              width: '100%',
              height: '100%',
              background: '#ffffff',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <InputExpand
              delay={0}
              query="Based on my financial condition, should I buy a new apple vision pro? Consider my current savings rate, runway, and market conditions."
            />
          </div>
        )}
        durationInFrames={FPS * 6}
        fps={FPS}
        width={WIDTH}
        height={HEIGHT}
      />

      {/* Preview: Multi-agent reasoning only */}
      <Composition
        id="ThinkingChainOnly"
        component={() => (
          <div
            style={{
              width: '100%',
              height: '100%',
              background: '#ffffff',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <ThinkingChain delay={0} />
          </div>
        )}
        durationInFrames={FPS * 5}
        fps={FPS}
        width={WIDTH}
        height={HEIGHT}
      />
    </>
  );
};
