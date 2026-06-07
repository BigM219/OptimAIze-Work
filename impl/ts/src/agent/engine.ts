// Agent engine: scripted (deterministic) and LLM (ReAct) loops over one sandbox.
// Mirrors the Python engine.py, including the exact Remotion command sequence.

import { getManager, type SandboxManager } from "../sandbox/manager.js";
import { OpenRouterClient } from "./llm-client.js";
import { buildSystemPrompt, buildUserPrompt } from "./prompts.js";
import { executeTool, parseAction, type ToolCall } from "./tools.js";
import { getRunStore, type RunStore } from "./runs.js";

const MAX_STEPS = 30;
const MAX_MESSAGES = 24;

export const SCRIPTED_COMPOSITION = `import React from 'react';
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
        background: \`rgba(255,255,255,\${glow * 0.14})\`, filter: 'blur(80px)',
        transform: \`scale(\${0.9 + intro * 0.25})\`,
      }} />
      <div style={{
        transform: \`scale(\${0.55 + intro * 0.45}) rotate(\${rotate}deg)\`,
        textAlign: 'center', padding: 64, borderRadius: 48,
        background: 'rgba(13, 17, 23, 0.58)', border: '2px solid rgba(255,255,255,0.22)',
        boxShadow: \`0 0 \${80 + glow * 80}px rgba(255,255,255,0.22)\`,
      }}>
        <div style={{fontSize: 42, letterSpacing: 8, opacity: 0.82}}>OPTIMAIZE-WORK</div>
        <div style={{fontSize: 104, fontWeight: 900, marginTop: 18}}>Agentic Video</div>
        <div style={{fontSize: 34, opacity: 0.82, marginTop: 24}}>Rendered inside an isolated sandbox</div>
      </div>
    </AbsoluteFill>
  );
};
`;

export const SCRIPTED_ROOT = `import React from 'react';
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
`;

export function scriptedActions(prompt: string): ToolCall[] {
  return [
    { thought: "Scaffold a blank Remotion project in this sandbox workdir.", tool: "run_command", args: { command: "npx --yes create-video@latest --yes --blank .", timeout_s: 600 } },
    { thought: "Inspect the generated src directory.", tool: "list_files", args: { path: "src" } },
    { thought: "Author the main Remotion composition.", tool: "write_file", args: { path: "src/AgentVideo.tsx", content: SCRIPTED_COMPOSITION } },
    { thought: "Register the composition as id=Video.", tool: "write_file", args: { path: "src/Root.tsx", content: SCRIPTED_ROOT } },
    { thought: "Install project dependencies (create-video only copies the template).", tool: "run_command", args: { command: "npm install --no-audit --no-fund", timeout_s: 1200 } },
    { thought: "Render the mp4 output for browser preview.", tool: "run_command", args: { command: "npx --no-install remotion render Video out/video.mp4", timeout_s: 1200 } },
    { thought: "Verify rendered output exists.", tool: "list_files", args: { path: "out" } },
    { thought: "The video has been rendered successfully.", tool: "finish", args: { summary: `Rendered a Remotion demo video for: ${prompt}`, output_path: "out/video.mp4" } },
  ];
}

export class AgentEngine {
  private store: RunStore;
  private manager: SandboxManager;

  constructor(opts: { store?: RunStore; manager?: SandboxManager } = {}) {
    this.store = opts.store ?? getRunStore();
    this.manager = opts.manager ?? getManager();
  }

  startRun(prompt: string, scripted = false): string {
    const run = this.store.create(prompt, scripted);
    // Fire-and-forget async worker; the API returns immediately.
    void this.runWorker(run.runId, scripted);
    return run.runId;
  }

  private cancelled(runId: string): boolean {
    return this.store.get(runId).cancelRequested;
  }

  private async runWorker(runId: string, scripted: boolean): Promise<void> {
    try {
      this.store.setState(runId, "running");
      const info = this.manager.create({ backend: "process" });
      this.store.setSandbox(runId, info.sandboxId);
      const prompt = this.store.get(runId).prompt;
      if (scripted) {
        await this.scriptedLoop(runId, info.sandboxId, prompt);
      } else {
        await this.llmLoop(runId, info.sandboxId, prompt);
      }
    } catch (e) {
      try {
        this.store.setState(runId, "failed", String(e));
      } catch {
        /* ignore */
      }
    }
    // Sandbox is intentionally kept alive for preview/snapshot.
  }

  private async scriptedLoop(runId: string, sandboxId: string, prompt: string): Promise<void> {
    const backend = this.manager.backendFor(sandboxId);
    let finalSummary: string | null = null;
    let finalOutput: string | null = null;
    for (const action of scriptedActions(prompt)) {
      if (this.cancelled(runId)) {
        this.store.setState(runId, "cancelled");
        return;
      }
      const result = await executeTool(backend, sandboxId, action);
      this.store.addStep(runId, action.thought, action.tool, action.args, result.observation);
      if (result.failed) {
        this.store.setState(runId, "failed", `Command failed (exit_code=${result.exitCode}) at step '${action.thought}'. See step log.`);
        return;
      }
      if (result.isFinish) {
        finalSummary = result.summary ?? null;
        finalOutput = result.outputPath ?? null;
        break;
      }
    }
    this.store.finish(runId, finalSummary, finalOutput);
  }

  private async llmLoop(runId: string, sandboxId: string, prompt: string): Promise<void> {
    const backend = this.manager.backendFor(sandboxId);
    const client = new OpenRouterClient();
    const messages: Array<{ role: string; content: string }> = [
      { role: "system", content: buildSystemPrompt() },
      { role: "user", content: buildUserPrompt(prompt) },
    ];
    for (let step = 0; step < MAX_STEPS; step++) {
      if (this.cancelled(runId)) {
        this.store.setState(runId, "cancelled");
        return;
      }
      const response = await client.chat(trimMessages(messages), { maxTokens: 2048, temperature: 0.25 });
      messages.push({ role: "assistant", content: response });
      const call = parseAction(response);
      if (!call) {
        messages.push({ role: "user", content: "Observation:\nERROR: Could not parse your action. Output exactly one JSON object in a ```json block." });
        continue;
      }
      const result = await executeTool(backend, sandboxId, call);
      this.store.addStep(runId, call.thought, call.tool, call.args, result.observation);
      if (result.isFinish) {
        this.store.finish(runId, result.summary ?? null, result.outputPath ?? null);
        return;
      }
      messages.push({ role: "user", content: `Observation:\n${result.observation}` });
    }
    throw new Error(`Agent hit max_steps=${MAX_STEPS} without finish().`);
  }
}

function trimMessages(messages: Array<{ role: string; content: string }>): Array<{ role: string; content: string }> {
  if (messages.length <= MAX_MESSAGES) return messages;
  return [messages[0], ...messages.slice(-(MAX_MESSAGES - 1))];
}
