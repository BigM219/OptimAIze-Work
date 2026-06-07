// Agent engine: scripted (deterministic) and LLM (ReAct) loops over one sandbox.
// Mirrors the Python engine.py, including the exact Remotion command sequence.
package agent

import (
	"fmt"

	"optimaize-work-go/internal/sandbox"
)

const (
	maxSteps    = 30
	maxMessages = 24
)

const scriptedComposition = `import React from 'react';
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
        background: ` + "`rgba(255,255,255,${glow * 0.14})`" + `, filter: 'blur(80px)',
        transform: ` + "`scale(${0.9 + intro * 0.25})`" + `,
      }} />
      <div style={{
        transform: ` + "`scale(${0.55 + intro * 0.45}) rotate(${rotate}deg)`" + `,
        textAlign: 'center', padding: 64, borderRadius: 48,
        background: 'rgba(13, 17, 23, 0.58)', border: '2px solid rgba(255,255,255,0.22)',
        boxShadow: ` + "`0 0 ${80 + glow * 80}px rgba(255,255,255,0.22)`" + `,
      }}>
        <div style={{fontSize: 42, letterSpacing: 8, opacity: 0.82}}>OPTIMAIZE-WORK</div>
        <div style={{fontSize: 104, fontWeight: 900, marginTop: 18}}>Agentic Video</div>
        <div style={{fontSize: 34, opacity: 0.82, marginTop: 24}}>Rendered inside an isolated sandbox</div>
      </div>
    </AbsoluteFill>
  );
};
`

const scriptedRoot = `import React from 'react';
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
`

func ScriptedActions(prompt string) []ToolCall {
	return []ToolCall{
		{Thought: "Scaffold a blank Remotion project in this sandbox workdir.", Tool: "run_command", Args: map[string]any{"command": "npx --yes create-video@latest --yes --blank .", "timeout_s": 600.0}},
		{Thought: "Inspect the generated src directory.", Tool: "list_files", Args: map[string]any{"path": "src"}},
		{Thought: "Author the main Remotion composition.", Tool: "write_file", Args: map[string]any{"path": "src/AgentVideo.tsx", "content": scriptedComposition}},
		{Thought: "Register the composition as id=Video.", Tool: "write_file", Args: map[string]any{"path": "src/Root.tsx", "content": scriptedRoot}},
		{Thought: "Install project dependencies (create-video only copies the template).", Tool: "run_command", Args: map[string]any{"command": "npm install --no-audit --no-fund", "timeout_s": 1200.0}},
		{Thought: "Render the mp4 output for browser preview.", Tool: "run_command", Args: map[string]any{"command": "npx --no-install remotion render Video out/video.mp4", "timeout_s": 1200.0}},
		{Thought: "Verify rendered output exists.", Tool: "list_files", Args: map[string]any{"path": "out"}},
		{Thought: "The video has been rendered successfully.", Tool: "finish", Args: map[string]any{"summary": "Rendered a Remotion demo video for: " + prompt, "output_path": "out/video.mp4"}},
	}
}

func buildSystemPrompt() string {
	return `You are an autonomous coding agent operating inside an isolated sandbox on Windows.
You build a short video using Remotion and render it to an mp4.

You act by emitting EXACTLY ONE JSON action per turn, inside a fenced ` + "```json" + ` block:
` + "```json" + `
{"thought": "why", "tool": "<tool>", "args": { ... }}
` + "```" + `

Tools: run_command{command,timeout_s}, write_file{path,content}, read_file{path},
list_files{path}, finish{summary,output_path}.

Remotion workflow: scaffold "npx --yes create-video@latest --yes --blank .";
"npm install --no-audit --no-fund"; write src/AgentVideo.tsx and src/Root.tsx with
<Composition id="Video" durationInFrames={150} fps={30} width={1920} height={1080} />;
render "npx --no-install remotion render Video out/video.mp4"; then finish.
Never start a dev server. Output exactly one JSON action per turn.`
}

func buildUserPrompt(task string) string {
	return "User request: " + task + "\n\nBegin now. Output exactly one JSON action in a ```json block."
}

type Engine struct {
	store   *RunStore
	manager *sandbox.Manager
}

func NewEngine(store *RunStore, manager *sandbox.Manager) *Engine {
	return &Engine{store: store, manager: manager}
}

func (e *Engine) StartRun(prompt string, scripted bool) string {
	run := e.store.Create(prompt, scripted)
	go e.runWorker(run.RunID, prompt, scripted)
	return run.RunID
}

func (e *Engine) runWorker(runID, prompt string, scripted bool) {
	e.store.SetState(runID, "running", nil)
	info, err := e.manager.Create("process", nil, nil)
	if err != nil {
		msg := err.Error()
		e.store.SetState(runID, "failed", &msg)
		return
	}
	e.store.SetSandbox(runID, info.SandboxID)
	if scripted {
		e.scriptedLoop(runID, info.SandboxID, prompt)
	} else {
		e.llmLoop(runID, info.SandboxID, prompt)
	}
}

func (e *Engine) scriptedLoop(runID, sandboxID, prompt string) {
	backend := e.manager.Backend()
	var finalSummary, finalOutput *string
	for _, action := range ScriptedActions(prompt) {
		if e.store.cancelRequested(runID) {
			e.store.SetState(runID, "cancelled", nil)
			return
		}
		result := ExecuteTool(backend, sandboxID, action)
		e.store.AddStep(runID, action.Thought, action.Tool, action.Args, result.Observation)
		if result.Failed {
			msg := fmt.Sprintf("Command failed (exit_code=%d) at step '%s'. See step log.", result.ExitCode, action.Thought)
			e.store.SetState(runID, "failed", &msg)
			return
		}
		if result.IsFinish {
			s, o := result.Summary, result.OutputPath
			finalSummary, finalOutput = &s, &o
			break
		}
	}
	e.store.Finish(runID, finalSummary, finalOutput)
}

func (e *Engine) llmLoop(runID, sandboxID, prompt string) {
	backend := e.manager.Backend()
	client := NewLLMClient()
	messages := []chatMessage{
		{Role: "system", Content: buildSystemPrompt()},
		{Role: "user", Content: buildUserPrompt(prompt)},
	}
	for step := 0; step < maxSteps; step++ {
		if e.store.cancelRequested(runID) {
			e.store.SetState(runID, "cancelled", nil)
			return
		}
		response, err := client.Chat(trimMessages(messages), 2048, 0.25)
		if err != nil {
			msg := err.Error()
			e.store.SetState(runID, "failed", &msg)
			return
		}
		messages = append(messages, chatMessage{Role: "assistant", Content: response})
		call := ParseAction(response)
		if call == nil {
			messages = append(messages, chatMessage{Role: "user", Content: "Observation:\nERROR: Could not parse your action. Output exactly one JSON object in a ```json block."})
			continue
		}
		result := ExecuteTool(backend, sandboxID, *call)
		e.store.AddStep(runID, call.Thought, call.Tool, call.Args, result.Observation)
		if result.IsFinish {
			e.store.Finish(runID, &result.Summary, &result.OutputPath)
			return
		}
		messages = append(messages, chatMessage{Role: "user", Content: "Observation:\n" + result.Observation})
	}
	msg := fmt.Sprintf("Agent hit max_steps=%d without finish().", maxSteps)
	e.store.SetState(runID, "failed", &msg)
}

func trimMessages(messages []chatMessage) []chatMessage {
	if len(messages) <= maxMessages {
		return messages
	}
	out := []chatMessage{messages[0]}
	out = append(out, messages[len(messages)-(maxMessages-1):]...)
	return out
}
