import React from 'react';
import {Composition} from 'remotion';
import {AgentVideo} from './AgentVideo';

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="Video"
      component={AgentVideo}
      durationInFrames={150}
      fps={30}
      width={1920}
      height={1080}
    />
  );
};
