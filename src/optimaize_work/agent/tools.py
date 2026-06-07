# Copyright (c) 2026 OptimAIze.
"""Agent tools — the only actions the agent can take, all scoped to ONE sandbox.

Each tool maps directly onto the existing ``Sandbox`` facade so there is no
lifecycle duplication. ``execute_tool`` is the single dispatch point used by both
the LLM-driven engine and the scripted test agent; it returns a short string
observation that gets fed back to the model.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from ..sandbox.facade import Sandbox

# Cap how much tool output goes back into the transcript, to bound context growth.
MAX_OBSERVATION_CHARS = 4000


@dataclass(frozen=True)
class ToolCall:
    tool: str
    args: dict
    thought: str = ""


@dataclass(frozen=True)
class ToolResult:
    observation: str
    is_finish: bool = False
    output_path: str | None = None
    summary: str | None = None
    # Non-zero/timeout/cap signals a failed command. None for non-command tools.
    exit_code: int | None = None
    failed: bool = False


def _truncate(text: str, limit: int = MAX_OBSERVATION_CHARS) -> str:
    if len(text) <= limit:
        return text
    head = text[: limit // 2]
    tail = text[-limit // 2 :]
    return f"{head}\n...[{len(text) - limit} chars truncated]...\n{tail}"


# The tool catalogue advertised to the model (kept in sync with execute_tool).
TOOL_SPECS = [
    {"tool": "run_command",
     "args": {"command": "string (shell command)", "timeout_s": "number (optional, default 120)"},
     "desc": "Run a shell command inside the sandbox. Use for npx/npm/node."},
    {"tool": "write_file",
     "args": {"path": "string (relative to workdir)", "content": "string"},
     "desc": "Create or overwrite a text file in the sandbox."},
    {"tool": "read_file",
     "args": {"path": "string"},
     "desc": "Read a text file from the sandbox."},
    {"tool": "list_files",
     "args": {"path": "string (optional, default '.')"},
     "desc": "List a directory in the sandbox."},
    {"tool": "finish",
     "args": {"summary": "string", "output_path": "string (path to the rendered .mp4)"},
     "desc": "Call when the video is rendered. Ends the run."},
]


def execute_tool(sandbox: Sandbox, call: ToolCall) -> ToolResult:
    """Dispatch one tool call against the sandbox and return an observation."""
    tool = call.tool
    args = call.args or {}

    if tool == "finish":
        return ToolResult(
            observation=f"FINISHED: {args.get('summary', '')}",
            is_finish=True,
            output_path=args.get("output_path"),
            summary=args.get("summary"),
        )

    if tool == "run_command":
        command = args.get("command")
        if not command:
            return ToolResult("ERROR: run_command requires 'command'.")
        timeout_s = float(args.get("timeout_s", 120))
        result = sandbox.commands.run(command, timeout_s=timeout_s)
        obs = (
            f"exit_code={result.exit_code} duration={result.duration_s}s"
            f"{' TIMED_OUT' if result.timed_out else ''}"
            f"{' KILLED_BY_CAP' if result.killed_by_cap else ''}\n"
            f"--- stdout ---\n{result.stdout}\n--- stderr ---\n{result.stderr}"
        )
        failed = (
            result.exit_code != 0 or result.timed_out or result.killed_by_cap
        )
        return ToolResult(_truncate(obs), exit_code=result.exit_code, failed=failed)

    if tool == "write_file":
        path, content = args.get("path"), args.get("content", "")
        if not path:
            return ToolResult("ERROR: write_file requires 'path'.")
        entry = sandbox.files.write(path, content)
        return ToolResult(f"wrote {entry.path} ({entry.size} bytes)")

    if tool == "read_file":
        path = args.get("path")
        if not path:
            return ToolResult("ERROR: read_file requires 'path'.")
        try:
            content = sandbox.files.read(path)
            return ToolResult(_truncate(f"--- {path} ---\n{content}"))
        except Exception as exc:  # noqa: BLE001
            return ToolResult(f"ERROR reading {path}: {exc}")

    if tool == "list_files":
        path = args.get("path", ".")
        try:
            entries = sandbox.files.list(path)
            listing = "\n".join(
                f"{'d' if e.is_dir else 'f'} {e.path} ({e.size}B)" for e in entries
            )
            return ToolResult(_truncate(f"--- {path} ---\n{listing}"))
        except Exception as exc:  # noqa: BLE001
            return ToolResult(f"ERROR listing {path}: {exc}")

    return ToolResult(
        f"ERROR: unknown tool {tool!r}. Valid tools: "
        + ", ".join(s["tool"] for s in TOOL_SPECS)
    )


def parse_action(text: str) -> ToolCall | None:
    """Extract one JSON action from model output.

    Accepts a fenced ```json block or a bare JSON object. Returns None if no
    valid action object is found (the engine then nudges the model).
    """
    candidate = _extract_json_block(text)
    if candidate is None:
        return None
    try:
        obj = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict) or "tool" not in obj:
        return None
    return ToolCall(
        tool=str(obj["tool"]).strip(),
        args=obj.get("args") or {},
        thought=str(obj.get("thought", "")),
    )


def _extract_json_block(text: str) -> str | None:
    """Find a JSON object: prefer a fenced block, else the last {...} span."""
    # Fenced ```json ... ``` or ``` ... ```
    fence = "```"
    if fence in text:
        parts = text.split(fence)
        for i in range(1, len(parts), 2):
            block = parts[i]
            if block.lstrip().lower().startswith("json"):
                block = block.split("\n", 1)[1] if "\n" in block else ""
            block = block.strip()
            if block.startswith("{"):
                return block
    # Fallback: whole first-to-last object span. Use the first opening brace so
    # nested objects (e.g. args:{...}) are preserved.
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return None
