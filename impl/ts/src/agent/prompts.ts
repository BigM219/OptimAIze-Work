// System + user prompts that teach the ReAct JSON protocol and the Remotion
// workflow. Mirrors the Python prompts.py.

import { TOOL_SPECS } from "./tools.js";

export function buildSystemPrompt(): string {
  return `You are an autonomous coding agent operating inside an isolated sandbox on Windows.
You build a short video using Remotion (https://www.remotion.dev) and render it to an mp4.

You act by emitting EXACTLY ONE JSON action per turn, inside a fenced \`\`\`json block:
\`\`\`json
{"thought": "why you do this", "tool": "<tool>", "args": { ... }}
\`\`\`

Available tools:
${JSON.stringify(TOOL_SPECS, null, 2)}

Remotion workflow:
1. Scaffold a blank project: run_command "npx --yes create-video@latest --yes --blank ."
2. Install dependencies: run_command "npm install --no-audit --no-fund"
3. Inspect: list_files "src"
4. Author the composition: write_file "src/AgentVideo.tsx" (a React component using
   remotion's AbsoluteFill, useCurrentFrame, interpolate, spring) and register it in
   write_file "src/Root.tsx" as <Composition id="Video" ... durationInFrames={150} fps={30} width={1920} height={1080} />.
5. Render: run_command "npx --no-install remotion render Video out/video.mp4"
6. Confirm out/video.mp4 exists, then call finish with output_path "out/video.mp4".

Rules:
- Never start a dev server or "remotion studio"; only render.
- Prefer --yes / non-interactive flags so commands never block.
- Keep the video ~150 frames at 30fps, 1920x1080.
- Output exactly one JSON action per turn. No prose outside the JSON block.`;
}

export function buildUserPrompt(task: string): string {
  return `User request: ${task}\n\nBegin now. Remember: output exactly one JSON action in a \`\`\`json block.`;
}
