import React from 'react';
import {Composition, registerRoot} from 'remotion';
import {LaunchFilm} from './LaunchFilm';

registerRoot(() => <Composition id="Leviathanvestry" component={LaunchFilm}
  width={1920} height={1080} fps={30} durationInFrames={1680}/>);
