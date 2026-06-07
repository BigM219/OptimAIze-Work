// Agent tools: a small action set scoped to one sandbox. The model emits one
// JSON action per turn; execute_tool dispatches it and returns an observation.

import type { ProcessBackend } from "../sandbox/process-backend.js";

const MAX_OBSERVATION_CHARS = 4000;

export interface ToolCall {
  tool: string;
  args: Record<string, unknown>;
  thought: string;
}

export interface ToolResult {
  observation: string;
  isFinish: boolean;
  outputPath?: string;
  summary?: string;
  exitCode?: number;
  failed: boolean;
}

export const TOOL_SPECS = [
  {
    tool: "run_command",
    args: { command: "string (shell command)", timeout_s: "number (optional, default 120)" },
    desc: "Run a shell command inside the sandbox. Use for npx/npm/node.",
  },
  {
    tool: "write_file",
    args: { path: "string (relative to workdir)", content: "string" },
    desc: "Create or overwrite a text file in the sandbox.",
  },
  { tool: "read_file", args: { path: "string" }, desc: "Read a text file from the sandbox." },
  { tool: "list_files", args: { path: "string (optional, default '.')" }, desc: "List a directory in the sandbox." },
  {
    tool: "finish",
    args: { summary: "string", output_path: "string (path to the rendered .mp4)" },
    desc: "Call when the video is rendered. Ends the run.",
  },
];

function truncate(text: string, limit = MAX_OBSERVATION_CHARS): string {
  if (text.length <= limit) return text;
  const head = text.slice(0, Math.floor(limit / 2));
  const tail = text.slice(-Math.floor(limit / 2));
  return `${head}\n...[${text.length - limit} chars truncated]...\n${tail}`;
}

export async function executeTool(backend: ProcessBackend, sandboxId: string, call: ToolCall): Promise<ToolResult> {
  const args = call.args ?? {};
  switch (call.tool) {
    case "finish":
      return {
        observation: `FINISHED: ${String(args.summary ?? "")}`,
        isFinish: true,
        outputPath: args.output_path as string | undefined,
        summary: args.summary as string | undefined,
        failed: false,
      };
    case "run_command": {
      const command = args.command as string | undefined;
      if (!command) return { observation: "ERROR: run_command requires 'command'.", isFinish: false, failed: true };
      const timeoutS = Number(args.timeout_s ?? 120);
      const r = await backend.exec(sandboxId, command, { timeoutS });
      const flags = `${r.timedOut ? " TIMED_OUT" : ""}${r.killedByCap ? " KILLED_BY_CAP" : ""}`;
      const obs = `exit_code=${r.exitCode} duration=${r.durationS.toFixed(3)}s${flags}\n--- stdout ---\n${r.stdout}\n--- stderr ---\n${r.stderr}`;
      const failed = r.exitCode !== 0 || r.timedOut || r.killedByCap;
      return { observation: truncate(obs), isFinish: false, exitCode: r.exitCode, failed };
    }
    case "write_file": {
      const p = args.path as string | undefined;
      if (!p) return { observation: "ERROR: write_file requires 'path'.", isFinish: false, failed: true };
      const entry = backend.writeFile(sandboxId, p, String(args.content ?? ""));
      return { observation: `wrote ${entry.path} (${entry.size} bytes)`, isFinish: false, failed: false };
    }
    case "read_file": {
      const p = args.path as string | undefined;
      if (!p) return { observation: "ERROR: read_file requires 'path'.", isFinish: false, failed: true };
      try {
        const content = backend.readFile(sandboxId, p, false) as string;
        return { observation: truncate(`--- ${p} ---\n${content}`), isFinish: false, failed: false };
      } catch (e) {
        return { observation: `ERROR reading ${p}: ${String(e)}`, isFinish: false, failed: true };
      }
    }
    case "list_files": {
      const p = (args.path as string | undefined) ?? ".";
      try {
        const entries = backend.list(sandboxId, p);
        const listing = entries.map((e) => `${e.isDir ? "d" : "f"} ${e.path} (${e.size}B)`).join("\n");
        return { observation: truncate(`--- ${p} ---\n${listing}`), isFinish: false, failed: false };
      } catch (e) {
        return { observation: `ERROR listing ${p}: ${String(e)}`, isFinish: false, failed: true };
      }
    }
    default:
      return {
        observation: `ERROR: unknown tool '${call.tool}'. Valid tools: ${TOOL_SPECS.map((s) => s.tool).join(", ")}`,
        isFinish: false,
        failed: true,
      };
  }
}

// Parse one JSON action from model output: a fenced ```json block or a bare
// object. Returns null if none found (the engine then nudges the model).
export function parseAction(text: string): ToolCall | null {
  const block = extractJsonBlock(text);
  if (!block) return null;
  try {
    const obj = JSON.parse(block);
    if (typeof obj !== "object" || obj === null || typeof obj.tool !== "string") return null;
    return { tool: obj.tool, args: obj.args ?? {}, thought: obj.thought ?? "" };
  } catch {
    return null;
  }
}

function extractJsonBlock(text: string): string | null {
  // Prefer fenced blocks.
  const parts = text.split("```");
  for (let i = 1; i < parts.length; i += 2) {
    let chunk = parts[i].trimStart();
    if (chunk.toLowerCase().startsWith("json")) chunk = chunk.slice(4);
    chunk = chunk.trim();
    if (chunk.startsWith("{")) return chunk;
  }
  // Fallback: first '{' to last '}'.
  const start = text.indexOf("{");
  const end = text.lastIndexOf("}");
  if (start !== -1 && end !== -1 && end > start) return text.slice(start, end + 1);
  return null;
}
