# OptimAIze-Work — Implementation Comparison

All implementations serve the identical HTTP API on port 8002 and pass the same
end-to-end verification (scripted Remotion render, snapshot/restore re-render,
file jail, Job Object caging). Metrics are measured on the development host
(Ryzen 5 5600H, 16 GB RAM, Windows 11).

## Metrics

| Metric | Python (reference) | TypeScript | Go | Rust |
| --- | --- | --- | --- | --- |
| Cold start to `/health` 200 | ~1500 ms (uvicorn) | **650 ms** | _pending_ | _pending_ |
| Idle RSS | ~70 MB | **68 MB** | _pending_ | _pending_ |
| Distributable size | venv ~120 MB | dist 108 KB + node_modules 57 MB | _pending_ | _pending_ |
| Single-file binary | no | with SEA (later) | yes (`go build`) | yes (`cargo build --release`) |
| Scripted demo (install + render) | ~63 s | ~40 s | _pending_ | _pending_ |
| Re-render after restore | exit 0, ~33 s | exit 0, ~32 s | _pending_ | _pending_ |
| FFI cleanliness (Job Object) | ctypes (verbose) | koffi (struct encode/decode) | _pending_ | _pending_ |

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
_Pending._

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
