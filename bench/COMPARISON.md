# OptimAIze-Work — Implementation Comparison

All implementations serve the identical HTTP API on port 8002 and pass the same
end-to-end verification (scripted Remotion render, snapshot/restore re-render,
file jail, Job Object caging). Metrics are measured on the development host
(Ryzen 5 5600H, 16 GB RAM, Windows 11).

## Metrics

| Metric | Python (reference) | TypeScript | Go | Rust |
| --- | --- | --- | --- | --- |
| Cold start to `/health` 200 | ~1500 ms (uvicorn) | 650 ms | **124 ms** | _pending_ |
| Idle RSS | ~70 MB | 68 MB | **9 MB** | _pending_ |
| Distributable size | venv ~120 MB | dist 108 KB + node_modules 57 MB | **single 10.9 MB binary** | _pending_ |
| Single-file binary | no | with SEA (later) | yes (`go build`) | yes (`cargo build --release`) |
| Scripted demo (install + render) | ~63 s | ~40 s | ~40 s | _pending_ |
| Re-render after restore | exit 0, ~33 s | exit 0, ~32 s | exit 0, ~32 s | _pending_ |
| FFI cleanliness (Job Object) | ctypes (verbose) | koffi (struct encode/decode) | x/sys/windows (clean syscalls) | _pending_ |
| Cage-before-execute | full (CREATE_SUSPENDED) | spawn-then-assign (race) | **full (CREATE_SUSPENDED)** | _pending_ |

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
_Pending._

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
