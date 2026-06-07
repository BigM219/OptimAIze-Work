# Copyright (c) 2026 OptimAIze.
"""Autonomous agent engine for sandboxed Remotion video creation."""

from __future__ import annotations

import json
import logging
import threading
from typing import Iterable

from ..sandbox.facade import Sandbox
from .llm_client import LLMUnavailable, OpenRouterClient
from .prompts import build_system_prompt, build_user_prompt
from .runs import RunStore, get_run_store
from .tools import ToolCall, execute_tool, parse_action

logger = logging.getLogger(__name__)

MAX_STEPS = 30
MAX_MESSAGES = 24


SCRIPTED_COMPOSITION = r'''import React from 'react';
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
      color: 'white',
      justifyContent: 'center',
      alignItems: 'center',
      fontFamily: 'Inter, Segoe UI, sans-serif',
      overflow: 'hidden',
    }}>
      <div style={{
        position: 'absolute', width: 900, height: 900, borderRadius: 999,
        background: `rgba(255,255,255,${glow * 0.14})`, filter: 'blur(80px)',
        transform: `scale(${0.9 + intro * 0.25})`,
      }} />
      <div style={{
        transform: `scale(${0.55 + intro * 0.45}) rotate(${rotate}deg)`,
        textAlign: 'center',
        padding: 64,
        borderRadius: 48,
        background: 'rgba(13, 17, 23, 0.58)',
        border: '2px solid rgba(255,255,255,0.22)',
        boxShadow: `0 0 ${80 + glow * 80}px rgba(255,255,255,0.22)`,
      }}>
        <div style={{fontSize: 42, letterSpacing: 8, opacity: 0.82}}>OPTIMAIZE-WORK</div>
        <div style={{fontSize: 104, fontWeight: 900, marginTop: 18}}>Agentic Video</div>
        <div style={{fontSize: 34, opacity: 0.82, marginTop: 24}}>Rendered inside an isolated sandbox</div>
      </div>
    </AbsoluteFill>
  );
};
'''

SCRIPTED_ROOT = r'''import React from 'react';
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
'''


class AgentEngine:
    """Runs either an LLM-driven ReAct loop or a deterministic scripted run."""

    def __init__(self, *, store: RunStore | None = None) -> None:
        self.store = store or get_run_store()

    def start_run(self, prompt: str, *, scripted: bool = False) -> str:
        run = self.store.create(prompt, scripted=scripted)
        thread = threading.Thread(
            target=self._run_worker,
            args=(run.run_id,),
            daemon=True,
            name=f"optimaize-agent-{run.run_id}",
        )
        self.store.attach_thread(run.run_id, thread)
        thread.start()
        return run.run_id

    def _run_worker(self, run_id: str) -> None:
        run = self.store.get(run_id)
        sandbox: Sandbox | None = None
        try:
            self.store.set_state(run_id, "running")
            sandbox = Sandbox.create()
            self.store.set_sandbox(run_id, sandbox.id)
            if run.scripted:
                self._scripted_loop(run_id, sandbox, run.prompt)
            else:
                self._llm_loop(run_id, sandbox, run.prompt)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Agent run %s failed", run_id)
            try:
                self.store.set_state(run_id, "failed", error=str(exc))
            except Exception:
                pass
        # Do NOT destroy the sandbox on success: the UI needs to preview the mp4
        # and the user may snapshot it. Failed/cancelled runs also keep the workdir
        # for inspection. Cleanup is explicit via sandbox destroy.

    def _cancelled(self, run_id: str) -> bool:
        return self.store.get(run_id).cancel_requested

    def _scripted_loop(self, run_id: str, sandbox: Sandbox, prompt: str) -> None:
        """Deterministic test harness proving sandbox→render→mp4 independently of LLM."""
        sequence = list(scripted_actions(prompt))
        final_summary = None
        final_output = None
        for action in sequence:
            if self._cancelled(run_id):
                self.store.set_state(run_id, "cancelled")
                return
            result = execute_tool(sandbox, action)
            self.store.add_step(run_id, action.thought, action.tool, action.args, result.observation)
            if result.failed:
                # A command returned non-zero / timed out / hit a cap. Do not
                # pretend the render succeeded — surface the real failure.
                self.store.set_state(
                    run_id,
                    "failed",
                    error=(
                        f"Command failed (exit_code={result.exit_code}) at step "
                        f"'{action.thought}'. See step log."
                    ),
                )
                return
            if result.is_finish:
                final_summary = result.summary
                final_output = result.output_path
                break
        self.store.finish(run_id, summary=final_summary, output_path=final_output)

    def _llm_loop(self, run_id: str, sandbox: Sandbox, prompt: str) -> None:
        client = OpenRouterClient()
        messages = [
            {"role": "system", "content": build_system_prompt()},
            {"role": "user", "content": build_user_prompt(prompt)},
        ]
        for step in range(MAX_STEPS):
            if self._cancelled(run_id):
                self.store.set_state(run_id, "cancelled")
                return
            response = client.chat(_trim_messages(messages), max_tokens=2048, temperature=0.25)
            messages.append({"role": "assistant", "content": response})
            call = parse_action(response)
            if call is None:
                observation = "ERROR: Could not parse your action. Output exactly one JSON object in a ```json block."
                messages.append({"role": "user", "content": f"Observation:\n{observation}"})
                self.store.add_step(run_id, "parse error", "parse_action", {}, observation)
                continue

            result = execute_tool(sandbox, call)
            self.store.add_step(run_id, call.thought, call.tool, call.args, result.observation)
            messages.append({"role": "user", "content": f"Observation:\n{result.observation}"})
            if result.is_finish:
                self.store.finish(run_id, summary=result.summary, output_path=result.output_path)
                return

        raise RuntimeError(f"Agent hit max_steps={MAX_STEPS} without finish().")


def _trim_messages(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    """Keep system + recent transcript; observations are already truncated."""
    if len(messages) <= MAX_MESSAGES:
        return messages
    return [messages[0]] + messages[-(MAX_MESSAGES - 1):]


def scripted_actions(prompt: str) -> Iterable[ToolCall]:
    """Canonical Remotion flow used for UI/UX/log verification.

    This is NOT a product fallback; it proves the sandbox, npm, render, raw-file
    serving, and browser preview pipeline independent of LLM availability.
    """
    yield ToolCall(
        thought="Scaffold a blank Remotion project in this sandbox workdir.",
        tool="run_command",
        args={"command": "npx --yes create-video@latest --yes --blank .", "timeout_s": 600},
    )
    yield ToolCall(
        thought="Inspect the generated src directory.",
        tool="list_files",
        args={"path": "src"},
    )
    yield ToolCall(
        thought="Author the main Remotion composition.",
        tool="write_file",
        args={"path": "src/AgentVideo.tsx", "content": SCRIPTED_COMPOSITION},
    )
    yield ToolCall(
        thought="Register the composition as id=Video.",
        tool="write_file",
        args={"path": "src/Root.tsx", "content": SCRIPTED_ROOT},
    )
    yield ToolCall(
        thought="Install project dependencies (create-video only copies the template).",
        tool="run_command",
        args={"command": "npm install --no-audit --no-fund", "timeout_s": 1200},
    )
    yield ToolCall(
        thought="Render the mp4 output for browser preview.",
        tool="run_command",
        args={"command": "npx --no-install remotion render Video out/video.mp4", "timeout_s": 1200},
    )
    yield ToolCall(
        thought="Verify rendered output exists.",
        tool="list_files",
        args={"path": "out"},
    )
    yield ToolCall(
        thought="The video has been rendered successfully.",
        tool="finish",
        args={"summary": f"Rendered a Remotion demo video for: {prompt}", "output_path": "out/video.mp4"},
    )
