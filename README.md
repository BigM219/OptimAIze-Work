# OptimAIze-Work — Independent Agent Sandboxes

A modular Python child of the **OptimAIze** workspace that gives an Agentic AI an
**isolated environment** to run commands, code, and file operations **without
affecting the host machine** — with **zero idle resource cost**.

Isolation is provided by a **pluggable backend**. The default `process` backend
uses cheap Windows OS primitives (Job Objects + restricted token + integrity
drop + a filesystem jail) so an idle sandbox costs nothing. Heavier backends
(Windows Sandbox VM, WSL2, remote E2B) plug in behind the **same interface** for
stronger isolation when needed.

> This is **Phase 1 — sandbox only**. The openwork/Cowork/Codex-style agent
> control surface and the agent engine are a later phase.

---

## Security boundary (read this)

The default `process` backend is a **hardening layer, not a malware-grade
boundary**. It shares the host Windows kernel (no virtualization). It reliably:

- prevents **accidental** host damage (writes are jailed to the workdir),
- caps **CPU / RAM / process count** (no runaway, no fork bomb),
- **kills the whole process tree** on destroy.

It does **not** stop a determined malicious payload (kernel exploits, broad file
*reads*, or network exfiltration unless the network-off mode is active). For
untrusted/hostile code, escalate to a **vm**/**remote** backend — a one-line
change behind the same interface. Each sandbox advertises its `security_tier`.

---

## Interfaces

| Interface | Entry point | Default port |
|---|---|---|
| Python API | `from optimaize_work import Sandbox` | — |
| REST API (FastAPI) | `apps/api/optimaize_work_api/main.py` | 8002 |
| Web UI (single-file, served by the API) | `http://127.0.0.1:8002/` | 8002 |

## Install

```bash
# from the workspace root, into the shared parent venv
.venv/Scripts/python.exe -m pip install -e modules/OptimAIze-Work
.venv/Scripts/python.exe -m pip install "pywin32==311"   # Windows primitives
```

## Quick start (Python)

```python
from optimaize_work import Sandbox

with Sandbox.create() as sbx:                 # admission-checked, zero idle cost
    print(sbx.security_tier)                  # "process"
    r = sbx.commands.run("python --version")
    print(r.exit_code, r.stdout)
    sbx.files.write("hello.txt", "hi")
    print(sbx.files.read("hello.txt"))
# process tree killed + workdir removed on exit
```

## Run the API + Web UI

```bash
.venv/Scripts/python.exe -m uvicorn optimaize_work_api.main:app \
    --app-dir modules/OptimAIze-Work/apps/api --port 8002
# open http://127.0.0.1:8002/  (create/exec/files/destroy + live resource view)
```

### REST endpoints (under `/api/v1`)

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Liveness probe (always open) |
| GET | `/work/backends` | List backends + availability + tier |
| GET | `/work/runtime-config` | Resource budget + per-sandbox quota |
| GET | `/work/sandboxes` | List live sandboxes |
| POST | `/work/sandboxes` | Create a sandbox |
| POST | `/work/sandboxes/{id}/exec` | Run a command |
| GET | `/work/sandboxes/{id}/usage` | Live resource usage |
| GET/POST/DELETE | `/work/sandboxes/{id}/files` | List / write / remove (jailed) |
| GET | `/work/sandboxes/{id}/files/content` | Read a file |
| POST | `/work/sandboxes/{id}/kill` | Kill tree, keep files |
| DELETE | `/work/sandboxes/{id}` | Destroy (kill + remove workdir) |

## Backends

| Backend | Tier | Available here | Notes |
|---|---|---|---|
| `process` | process | ✅ | Default. Job Object caps + restricted token + Low IL + jail. Zero idle cost. |
| `windows-sandbox` | vm | ❌ stub | True VM boundary via `WindowsSandbox.exe` (`.wsb`). Needs the Windows Sandbox feature. |
| `wsl` | vm | ❌ stub | Linux workloads in a real WSL2 distro (cgroups v2 + netns). Needs a non-stub distro. |
| `e2b` | remote | ❌ stub | Off-host via E2B / E2B-compatible (CubeSandbox) cloud. Needs `E2B_API_KEY`. |

## Resource governance

Mirrors the OCR module: a `dev` (~50%) / `prod` (~80%) profile from
`OPTIMAIZE_ENV`, a machine budget from psutil-detected hardware, divided across
`OPTIMAIZE_WORK_MAX_SANDBOXES`. `Sandbox.create()` is admission-checked and
**refuses** (HTTP 503) rather than oversubscribing the host into a hang.

## Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `OPTIMAIZE_ENV` | `dev` | Resource profile (dev ~50% / prod ~80%) |
| `OPTIMAIZE_WORK_MAX_SANDBOXES` | 2 (dev) / 4 (prod) | Concurrency cap |
| `OPTIMAIZE_WORK_SANDBOX_ROOT` | `%LOCALAPPDATA%\OptimAIze-Work\sandboxes` | Workdir root |
| `OPTIMAIZE_API_KEY` | (unset) | Enables `X-API-Key` auth when set |
| `OPTIMAIZE_WORK_CORS_ORIGINS` | localhost dev | Allowed CORS origins (CSV) |

See `.env.example` for the full template (includes optional LLM-provider keys
used by the deferred agent-workflow phase).

## Tests

```bash
.venv/Scripts/python.exe -m pytest modules/OptimAIze-Work/tests/ -v
```

Cross-platform tests (resource policy, admission, path-jail, backend contract)
run anywhere; `test_process_backend_win.py` is gated to Windows + pywin32.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the isolation stack and design.
