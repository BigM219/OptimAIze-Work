# OptimAIze-Work Architecture

## 1. Scope

This phase implements **sandbox-only first**: an independent environment where an
Agentic AI can run commands/code/file operations without casually damaging the
host or exhausting resources. The broader openwork/Cowork/Codex/Antigravity
control surface and the custom agent loop are deferred.

The design borrows the layered mindset from CubeSandbox — stable API + backend
interface + isolation primitive — but not its Linux/KVM implementation, because
CubeSandbox requires Linux + KVM + eBPF + XFS reflink and cannot run natively on
this Windows 11 host.

---

## 2. Layers

```
Python facade / REST API / Web UI
        ↓
SandboxManager  (admission, live registry, workdir allocation)
        ↓
SandboxBackend ABC  (stable contract)
        ↓
ProcessSandboxBackend  (default, zero idle cost)
        ↓
Windows primitives: Job Object + integrity label + path jail
```

The interface mirrors the E2B / CubeSandbox SDK shape:

- `Sandbox.create()`
- `sandbox.commands.run(...)`
- `sandbox.files.write/read/list/remove(...)`
- `sandbox.kill()` / `sandbox.destroy()`

This keeps future backends swappable: `process`, `windows-sandbox`, `wsl`,
`e2b` all implement the same ABC.

---

## 3. Default backend: `process`

The default backend is chosen because it has **zero idle resource cost**. No VM,
container, or WSL distro is running in the background.

### 3.1 Job Object cage

On first command/spawn, the backend creates a Windows Job Object and applies:

- `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` — closing the job kills the tree.
- `JOB_OBJECT_LIMIT_JOB_MEMORY` — whole-tree RAM ceiling.
- `JOB_OBJECT_LIMIT_ACTIVE_PROCESS` — process-count / fork-bomb guard.
- `JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION` — no WER popups.
- `JobObjectCpuRateControlInformation` with `ENABLE | HARD_CAP` — CPU hard cap.

Processes launch with `CREATE_SUSPENDED`, are assigned to the Job via
`AssignProcessToJobObject`, then resumed via `NtResumeProcess`. This closes the
race where a child could spawn grandchildren before being assigned to the Job.

### 3.2 Filesystem jail

Every sandbox gets a fresh workdir:

```text
%LOCALAPPDATA%\OptimAIze-Work\sandboxes\<sandbox_id>\
```

All file operations pass through server-side validation:

- absolute paths are rejected,
- `..` traversal is rejected,
- symlink/reparse-point escapes are rejected,
- only paths contained by the real workdir are allowed.

The workdir is also stamped with a Low integrity label when pywin32 is present.

### 3.3 Integrity / token hardening

The code includes optional pywin32 wrappers for restricted tokens and Mandatory
Integrity Control. Integrity labeling is active in this phase; restricted-token
launch is prepared but intentionally conservative because creating a primary
token can require privileges not available in a normal unelevated process.

### 3.4 Network isolation

True process-level network isolation on Windows is hard without AppContainer or
WFP. Phase 1 reports `supports_network_isolation() == False` for `process`.
The AppContainer network-off path is stubbed and documented for Phase 2.

---

## 4. Resource governance

`resource_policy.py` mirrors OptimAIze-OCR's policy exactly:

- `OPTIMAIZE_ENV=dev` → target ~50% host utilization.
- `OPTIMAIZE_ENV=prod` → target ~80% host utilization.
- physical core count and RAM are detected via psutil.
- a machine budget is divided by `max_concurrent_sandboxes`.
- `Sandbox.create()` performs admission and refuses with a clear reason if the
  request would exceed concurrency, RAM budget, or free RAM.

On this host (Ryzen 5 5600H, ~15.4 GB RAM): dev profile budgets roughly 50% of
CPU and ~7.7 GB RAM, split across two sandboxes by default.

---

## 5. API and Web UI

The API follows the same FastAPI style as OptimAIze-OCR:

- `apps/api/optimaize_work_api/main.py`
- optional `OPTIMAIZE_API_KEY` auth (unset = local dev open)
- CORS configured by env
- domain errors map to HTTP status codes

A lightweight single-file web UI lives at `apps/web/index.html` and is served by
the same API process at `/`. It exercises the real API endpoints: create, exec,
write/list files, usage, kill, destroy.

---

## 6. Parent integration

The parent sees OptimAIze-Work through:

- `packages/parent-core/optimaize/modules/work_bridge.py`
- `apps/parent-api/.../services/modules/work_module_service.py`
- `module_registry.py` returning both OCR and Work modules

This mirrors the OCR bridge pattern: robust project-root discovery, child status
checks, temporary import path, and API launch helper.

---

## 7. Deferred work

- AppContainer network-off mode (`CreateAppContainerProfile` +
  `SECURITY_CAPABILITIES`, no network capabilities).
- Windows Filtering Platform per-process egress allow/deny rules.
- Real `WindowsSandboxBackend` with generated `.wsb` configs.
- Real `WSLSandboxBackend` with cgroups v2 and network namespaces.
- Real `RemoteE2BBackend` (and E2B-compatible CubeSandbox endpoint support).
- Snapshot/restore.
- Live resource streaming.
- Full agentic workflow engine and openwork-style control surface.
