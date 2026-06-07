// In-memory run store. Mirrors the Python runs.py state machine.

import crypto from "node:crypto";

export type RunState = "pending" | "running" | "succeeded" | "failed" | "cancelled";

export interface RunStep {
  index: number;
  timestamp: number;
  thought: string;
  tool: string;
  args: Record<string, unknown>;
  observation: string;
}

export interface Run {
  runId: string;
  prompt: string;
  sandboxId: string | null;
  state: RunState;
  scripted: boolean;
  createdAt: number;
  updatedAt: number;
  steps: RunStep[];
  finalOutputPath: string | null;
  finalSummary: string | null;
  error: string | null;
  cancelRequested: boolean;
}

export function runToWire(run: Run): Record<string, unknown> {
  return {
    run_id: run.runId,
    prompt: run.prompt,
    sandbox_id: run.sandboxId,
    state: run.state,
    scripted: run.scripted,
    created_at: run.createdAt,
    updated_at: run.updatedAt,
    steps: run.steps.map((s) => ({
      index: s.index,
      timestamp: s.timestamp,
      thought: s.thought,
      tool: s.tool,
      args: s.args,
      observation: s.observation,
    })),
    final_output_path: run.finalOutputPath,
    final_summary: run.finalSummary,
    error: run.error,
    cancel_requested: run.cancelRequested,
  };
}

export class RunStore {
  private runs = new Map<string, Run>();

  create(prompt: string, scripted = false): Run {
    const now = Date.now() / 1000;
    const run: Run = {
      runId: `run_${crypto.randomBytes(6).toString("hex")}`,
      prompt,
      sandboxId: null,
      state: "pending",
      scripted,
      createdAt: now,
      updatedAt: now,
      steps: [],
      finalOutputPath: null,
      finalSummary: null,
      error: null,
      cancelRequested: false,
    };
    this.runs.set(run.runId, run);
    return run;
  }

  get(id: string): Run {
    const run = this.runs.get(id);
    if (!run) throw new Error(`Run not found: ${id}`);
    return run;
  }

  list(): Run[] {
    return [...this.runs.values()].sort((a, b) => b.createdAt - a.createdAt);
  }

  setState(id: string, state: RunState, error?: string): void {
    const run = this.get(id);
    run.state = state;
    if (error !== undefined) run.error = error;
    run.updatedAt = Date.now() / 1000;
  }

  setSandbox(id: string, sandboxId: string): void {
    const run = this.get(id);
    run.sandboxId = sandboxId;
    run.updatedAt = Date.now() / 1000;
  }

  addStep(id: string, thought: string, tool: string, args: Record<string, unknown>, observation: string): void {
    const run = this.get(id);
    run.steps.push({ index: run.steps.length, timestamp: Date.now() / 1000, thought, tool, args, observation });
    run.updatedAt = Date.now() / 1000;
  }

  finish(id: string, summary: string | null, outputPath: string | null): void {
    const run = this.get(id);
    run.state = "succeeded";
    run.finalSummary = summary;
    run.finalOutputPath = outputPath;
    run.updatedAt = Date.now() / 1000;
  }

  cancel(id: string): Run {
    const run = this.get(id);
    run.cancelRequested = true;
    if (run.state === "pending" || run.state === "running") run.state = "cancelled";
    run.updatedAt = Date.now() / 1000;
    return run;
  }
}

let store: RunStore | null = null;
export function getRunStore(): RunStore {
  if (!store) store = new RunStore();
  return store;
}
