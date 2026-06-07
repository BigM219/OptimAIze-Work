import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';

export const AgentVideo: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const intro = spring({frame, fps, config: {damping: 12, stiffness: 90}});
  const pulse = Math.sin(frame / 8) * 0.5 + 0.5;
  const rotate = interpolate(frame, [0, 150], [-6, 6]);
  const glow = interpolate(pulse, [0, 1], [0.25, 0.85]);

  return (
    <AbsoluteFill style={{
      background: 'linear-gradient(135deg, #0d1117 0%, #1f6feb 48%, #8b5cf6 100%)',
      color: 'white', justifyContent: 'center', alignItems: 'center',
      fontFamily: 'Inter, Segoe UI, sans-serif', overflow: 'hidden',
    }}>
      <div style={{
        position: 'absolute', width: 900, height: 900, borderRadius: 999,
        background: `rgba(255,255,255,${glow * 0.14})`, filter: 'blur(80px)',
        transform: `scale(${0.9 + intro * 0.25})`,
      }} />
      <div style={{
        transform: `scale(${0.55 + intro * 0.45}) rotate(${rotate}deg)`,
        textAlign: 'center', padding: 64, borderRadius: 48,
        background: 'rgba(13, 17, 23, 0.58)', border: '2px solid rgba(255,255,255,0.22)',
        boxShadow: `0 0 ${80 + glow * 80}px rgba(255,255,255,0.22)`,
      }}>
        <div style={{fontSize: 42, letterSpacing: 8, opacity: 0.82}}>OPTIMAIZE-WORK</div>
        <div style={{fontSize: 104, fontWeight: 900, marginTop: 18}}>Agentic Video</div>
        <div style={{fontSize: 34, opacity: 0.82, marginTop: 24}}>Rendered inside an isolated sandbox</div>
      </div>
    </AbsoluteFill>
  );
};
