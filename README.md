# OptimAIze-Work

An agentic **harness** with first-class **sandbox + environment management**.
Same category as openwork, Claude Code/Cowork, Codex, and Antigravity — it calls
an LLM HTTP API and orchestrates tools; it runs **no model and does no ML
compute** itself. Its distinguishing capability is creating fully isolated,
per-project sandboxes an agent can work inside without polluting the host, with
fast create / destroy / snapshot / restore.

## Why multiple implementations

Because this is a harness (I/O-bound, long-lived, distributed as a tool), the
runtime should be lightweight, fast to start, near-zero idle, and easy to ship as
a single binary. Python is a poor fit for that profile (and Microsoft Store
Python's `%LOCALAPPDATA%` virtualization actively breaks sandbox CWD handling on
Windows). None of the reference harnesses use Python (openwork = TypeScript,
Codex = Rust).

This repository therefore hosts **comparable prototypes in several languages**,
all serving the **same HTTP API on port 8002**, so the production runtime can be
chosen from real measurements rather than preference.

```
impl/
  python/   Reference implementation (kept for history). FastAPI + ctypes/pywin32.
  ts/       TypeScript (Node 24) — Hono, koffi FFI.
  go/        Go — net/http, golang.org/x/sys/windows.
  rust/     Rust — axum + tokio, windows crate.
bench/      Metrics harness: cold-start, idle RSS, binary size, demo timing.
```

## Shared contract (every implementation)

- HTTP API under `/api/v1` on **:8002** (health, backends, runtime-config, sandbox
  CRUD + exec + usage + kill, jailed files incl. `files/raw` with HTTP Range,
  snapshot/restore, agent runs). Optional `X-API-Key` auth.
- **Process sandbox backend**: host process caged by a Windows **Job Object**
  (CPU rate hard-cap, job memory cap, active-process cap, kill-on-job-close),
  cage-before-execute (`CREATE_SUSPENDED` -> assign to job -> `NtResumeProcess`),
  filesystem jail, UTF-8 capture, zero idle cost. Sandbox root lives under
  `~/.optimaize-work/sandboxes` (never `%LOCALAPPDATA%`).
- **Snapshot/restore**: zip of the workdir using Windows extended-length (`\\?\`)
  paths so deep `node_modules` survive; sidecar metadata; zip-slip guard.
- **Resource governance**: dev ~= 50% / prod ~= 80% targets (`OPTIMAIZE_ENV`),
  admission control over a concurrency cap and a RAM budget.
- **Agent engine**: ReAct text-JSON protocol, tools
  (`run_command`/`write_file`/`read_file`/`list_files`/`finish`), OpenRouter
  client, in-memory run store.
- **Web UI**: single served page with sandbox controls and a Remotion **Video
  Studio** (scripted + LLM modes, in-browser `<video>` preview).

## Reference workload

The demo agent builds a real video with [Remotion](https://github.com/remotion-dev/remotion)
inside a sandbox: scaffold (`npx create-video`), author the composition, install
deps, render an `.mp4`, preview it in the browser — proving per-project
environment isolation end to end.

## Security boundary (honest)

The `process` backend is **hardening, not a VM boundary**: it shares the host
kernel. It blocks accidental damage and resource exhaustion and isolates
per-project dependencies; it does not contain hostile code. Stronger tiers
(`windows-sandbox`, `wsl`, remote `e2b`) are registered as backends and reported
unavailable until implemented.
