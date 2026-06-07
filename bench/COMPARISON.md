# OptimAIze-Work — Implementation Comparison

All implementations serve the identical HTTP API on port 8002 and pass the same
end-to-end verification (scripted Remotion render, snapshot/restore re-render,
file jail, Job Object caging). Metrics are measured on the development host
(Ryzen 5 5600H, 16 GB RAM, Windows 11).

## Metrics

| Metric | Python (reference) | TypeScript | Go | Rust |
| --- | --- | --- | --- | --- |
| Cold start to `/health` 200 | ~1500 ms (uvicorn) | 650 ms | **124 ms** | 656 ms |
| Idle RSS | ~70 MB | 68 MB | **9 MB** | 9 MB |
| Distributable size | venv ~120 MB | dist 108 KB + node_modules 57 MB | single 10.9 MB binary | **single 2.3 MB binary** |
| Single-file binary | no | with SEA (later) | yes (`go build`) | yes (`cargo build --release`) |
| Scripted demo (install + render) | ~63 s | ~40 s | ~40 s | ~40 s |
| Re-render after restore | exit 0, ~33 s | exit 0, ~32 s | exit 0, ~32 s | exit 0, ~33 s |
| FFI cleanliness (Job Object) | ctypes (verbose) | koffi (struct encode/decode) | x/sys/windows (clean syscalls) | windows crate (typed, safest) |
| Cage-before-execute | full (CREATE_SUSPENDED) | spawn-then-assign (race) | full (CREATE_SUSPENDED) | full (CREATE_SUSPENDED) |

## Notes per implementation

### Python (`impl/python`)
Reference. FastAPI + uvicorn; Win32 via ctypes/pywin32. Kept for history. Heavy
startup and footprint; awkward single-binary distribution; MSIX Python breaks
`%LOCALAPPDATA%` (root moved to `~/.optimaize-work`).

### TypeScript (`impl/ts`)
Node 24 + Hono + `@hono/node-server`. Job Object via **koffi** FFI
(`kernel32`/`ntdll`), `yazl`/`yauzl` for `\\?\` long-path zip, built-in `fetch`
for OpenRouter. Caging caveat: Node cannot spawn `CREATE_SUSPENDED`, so the child
is assigned to the Job immediately after spawn (tiny race; acceptable for a
hardening tier). 8 contract tests pass; full demo verified.

### Go (`impl/go`)
Stdlib `net/http` + `golang.org/x/sys/windows` for the Job Object,
`archive/zip` for `\\?\` long-path snapshots, `net/http` client for OpenRouter.
Go can spawn `CREATE_SUSPENDED`, so it does the full cage-before-execute
sequence (spawn suspended -> assign to job -> `NtResumeProcess`) like Python.
Compiles to a single 10.9 MB binary with no runtime dependency. Fastest cold
start and smallest idle footprint measured. Contract tests pass; full demo
(scripted render + snapshot/restore re-render) verified end-to-end.

### Rust (`impl/rust`)
axum + tokio; Job Object via the typed `windows` crate (`Win32::System::JobObjects`),
`NtResumeProcess` loaded dynamically; `zip` + `walkdir` for `\\?\` long-path
snapshots; `ureq` for OpenRouter. Full cage-before-execute (CREATE_SUSPENDED).
Smallest distributable (2.3 MB, `opt-level=z` + LTO + strip), 9 MB idle RSS.
Cold start ~656 ms (tokio runtime + TLS init); the steady-state footprint is the
draw, not boot time. 7 inline unit tests pass; full demo verified end-to-end.

## Recommendation

For this harness (I/O-bound, long-lived, single-binary distribution) the
contenders are **Go** and **Rust**:

- **Go** — fastest cold start (124 ms), 9 MB idle, one 10.9 MB binary with zero
  external toolchain at runtime, the simplest FFI, and the least code. Best
  default for shipping and operating.
- **Rust** — smallest binary (2.3 MB), 9 MB idle, the safest/most-typed Win32
  bindings, but higher cold start and the longest build/iteration time.
- **TypeScript** — best agent/MCP ecosystem and fastest to extend, but 68 MB
  idle and a 57 MB node_modules make it the heaviest to ship.
- **Python** — reference only; heaviest startup and the MSIX `%LOCALAPPDATA%`
  hazard. Keep for history.

**Suggested production runtime: Go** (operational simplicity + lowest cold
start), with Rust as the choice if absolute footprint or memory-safety of the
FFI layer is the priority.

## Verification checklist (per impl)

- [x] (ts) `/health` 200, backends listed, process backend available
- [x] (ts) sandbox create/exec/usage; node runs caged in jailed workdir
- [x] (ts) file jail blocks `..` and absolute/drive paths (400)
- [x] (ts) scripted Remotion run -> `out/video.mp4` (2,512,103 bytes)
- [x] (ts) `files/raw` serves `video/mp4` 200 + Range 206
- [x] (ts) snapshot -> destroy -> restore -> re-render (no reinstall), both exit 0
- [x] (ts) 8 contract unit tests pass
- [x] (go) `/health` 200, backends listed, process backend available
- [x] (go) sandbox create/exec/usage; node runs caged in jailed workdir
- [x] (go) file jail blocks `..` and absolute/drive paths (400)
- [x] (go) admission control enforces dev concurrency cap (503)
- [x] (go) scripted Remotion run -> `out/video.mp4` (2,512,103 bytes)
- [x] (go) `files/raw` serves `video/mp4` 200 + Range 206
- [x] (go) snapshot -> destroy -> restore -> re-render (no reinstall), both exit 0
- [x] (go) contract tests pass (jail, snapshot round-trip, action parser, scripted)
- [x] (rust) `/health` 200, backends listed, process backend available
- [x] (rust) sandbox create/exec/usage; node runs caged in jailed workdir
- [x] (rust) file jail blocks `..` and absolute/drive paths (400); relative paths normalized
- [x] (rust) scripted Remotion run -> `out/video.mp4` (2,512,103 bytes)
- [x] (rust) `files/raw` serves `video/mp4` 200 + Range 206
- [x] (rust) snapshot -> destroy -> restore -> re-render (no reinstall), both exit 0
- [x] (rust) 7 inline unit tests pass (jail, action parser, scripted shape)

## LLM-driven run (Go impl, real model)

The agent loop was exercised end-to-end with a real OpenRouter model (no scripted
sequence). `OPENROUTER_MODEL` accepts a comma-separated ordered fallback list;
the client tries each model in turn until one returns a usable completion:

```
moonshotai/kimi-k2.6:free, nvidia/nemotron-3-ultra-550b-a55b:free,
poolside/laguna-m.1:free, openrouter/owl-alpha
```

Observed at test time: kimi-k2.6 returned 429 (rate-limited) -> fell back to
nemotron-3-ultra, which drove the whole run. Prompt: "Create a 5-second video
showing the text Hello OptimAIze on an animated dark-blue gradient background
with a subtle glow." The model **authored the project itself** (its own
`AgentVideo.tsx`, distinct from the scripted template) and **debugged two real
errors autonomously** — a wrong `index.ts` import and an `interpolateColors`
misuse — before rendering. 12 steps, state `succeeded`, `out/video.mp4` =
1,120,979 bytes, served `video/mp4` 200 + Range. This confirms the LLM path,
not just the scripted test path, works.
