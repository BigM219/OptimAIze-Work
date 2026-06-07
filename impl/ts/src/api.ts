// HTTP API: reproduces the Python module's routes exactly (snake_case wire
// format, same paths under /api/v1, same status codes). Served by Hono.

import { Hono } from "hono";
import { cors } from "hono/cors";
import fs from "node:fs";
import { getManager } from "./sandbox/manager.js";
import { DEFAULT_BACKEND } from "./sandbox/manager.js";
import { getSandboxPolicy, policyToWire } from "./policy.js";
import { AgentEngine } from "./agent/engine.js";
import { getRunStore, runToWire } from "./agent/runs.js";
import {
  execResultToWire,
  fileEntryToWire,
  infoToWire,
  quotaToWire,
  usageToWire,
  WorkError,
  type SandboxQuota,
} from "./types.js";

const SERVICE = "OptimAIze Work API";
const VERSION = "0.1.0";

const engine = new AgentEngine();

function requireApiKey(c: { req: { header(name: string): string | undefined } }): void {
  const expected = (process.env.OPTIMAIZE_API_KEY ?? "").trim();
  if (!expected) return; // unset = open (local use)
  const got = c.req.header("X-API-Key");
  if (!got || got !== expected) {
    const err = new WorkError("Missing or invalid API key.");
    err.status = 401;
    throw err;
  }
}

export function buildApp(): Hono {
  const app = new Hono();
  app.use("*", cors());

  // Map domain errors -> HTTP status, like the Python exception handlers.
  app.onError((err, c) => {
    const status = err instanceof WorkError ? err.status : 500;
    return c.json({ detail: String(err.message ?? err) }, status as 400);
  });

  // Root health + UI.
  app.get("/health", (c) => c.json({ ok: true, service: SERVICE, version: VERSION }));
  app.get("/", (c) => {
    const url = new URL("./web/index.html", import.meta.url);
    try {
      const html = fs.readFileSync(url, "utf-8");
      return c.html(html);
    } catch {
      return c.text("OptimAIze-Work (TS). Web UI not found.", 200);
    }
  });

  const v1 = new Hono();

  v1.get("/health", (c) =>
    c.json({ ok: true, service: SERVICE, version: VERSION, platform: process.platform, default_backend: DEFAULT_BACKEND }),
  );

  // All /work routes are API-key protected.
  const work = new Hono();
  work.use("*", async (c, next) => {
    requireApiKey(c);
    await next();
  });

  work.get("/backends", (c) => c.json({ backends: getManager().listBackends() }));
  work.get("/runtime-config", (c) => c.json({ policy: policyToWire(getSandboxPolicy()) }));

  work.get("/sandboxes", (c) => {
    const mgr = getManager();
    return c.json({
      sandboxes: mgr.list().map(infoToWire),
      live: mgr.liveCount(),
      max: mgr.policy().maxConcurrentSandboxes,
    });
  });

  work.post("/sandboxes", async (c) => {
    const body = (await c.req.json().catch(() => ({}))) as {
      backend?: string;
      quota?: Record<string, unknown>;
      env?: Record<string, string>;
    };
    const mgr = getManager();
    let quota: SandboxQuota | undefined;
    if (body.quota) {
      const base = getSandboxPolicy();
      const dq = { cpuRatePct: base.perSandboxCpuPct, ramBytes: base.perSandboxRamBytes, maxProcesses: 64, wallClockTimeoutS: 300, network: "none" as const, integrity: "low" as const };
      quota = {
        cpuRatePct: (body.quota.cpu_rate_pct as number) ?? dq.cpuRatePct,
        ramBytes: (body.quota.ram_bytes as number) ?? dq.ramBytes,
        maxProcesses: (body.quota.max_processes as number) ?? dq.maxProcesses,
        wallClockTimeoutS: (body.quota.wall_clock_timeout_s as number) ?? dq.wallClockTimeoutS,
        network: (body.quota.network as "none" | "allowed") ?? dq.network,
        integrity: (body.quota.integrity as "untrusted" | "low" | "medium") ?? dq.integrity,
      };
    }
    const info = mgr.create({ backend: body.backend ?? "process", quota, env: body.env });
    return c.json(infoToWire(info));
  });

  work.get("/sandboxes/:id", (c) => c.json(infoToWire(getManager().get(c.req.param("id")))));

  work.post("/sandboxes/:id/exec", async (c) => {
    const id = c.req.param("id");
    const body = (await c.req.json().catch(() => ({}))) as {
      command?: string | string[];
      cwd?: string;
      env?: Record<string, string>;
      timeout_s?: number;
      stdin?: string;
    };
    const mgr = getManager();
    mgr.get(id); // 404 if missing
    const r = await mgr.backendFor(id).exec(id, body.command ?? "", {
      cwd: body.cwd,
      env: body.env,
      timeoutS: body.timeout_s ?? null,
      stdin: body.stdin,
    });
    return c.json(execResultToWire(r));
  });

  work.get("/sandboxes/:id/usage", (c) => {
    const id = c.req.param("id");
    getManager().get(id);
    return c.json(usageToWire(getManager().backendFor(id).getResourceUsage(id)));
  });

  work.get("/sandboxes/:id/files", (c) => {
    const id = c.req.param("id");
    getManager().get(id);
    const p = c.req.query("path") ?? ".";
    return c.json({ entries: getManager().backendFor(id).list(id, p).map(fileEntryToWire) });
  });

  work.post("/sandboxes/:id/files", async (c) => {
    const id = c.req.param("id");
    getManager().get(id);
    const body = (await c.req.json()) as { path: string; content?: string };
    const entry = getManager().backendFor(id).writeFile(id, body.path, body.content ?? "");
    return c.json(fileEntryToWire(entry));
  });

  work.get("/sandboxes/:id/files/content", (c) => {
    const id = c.req.param("id");
    getManager().get(id);
    const p = c.req.query("path");
    if (!p) return c.json({ detail: "path is required" }, 400);
    const content = getManager().backendFor(id).readFile(id, p, false) as string;
    return c.json({ path: p, content });
  });

  work.delete("/sandboxes/:id/files", (c) => {
    const id = c.req.param("id");
    getManager().get(id);
    const p = c.req.query("path");
    if (!p) return c.json({ detail: "path is required" }, 400);
    getManager().backendFor(id).remove(id, p);
    return c.json({ ok: true, removed: p });
  });

  // Raw file with HTTP Range support (browser <video> needs 206).
  work.get("/sandboxes/:id/files/raw", (c) => {
    const id = c.req.param("id");
    getManager().get(id);
    const p = c.req.query("path");
    if (!p) return c.json({ detail: "path is required" }, 400);
    const abs = getManager().backendFor(id).rawPath(id, p);
    return serveFileWithRange(c, abs);
  });

  work.post("/sandboxes/:id/snapshot", async (c) => {
    const id = c.req.param("id");
    getManager().get(id);
    const ref = await getManager().snapshot(id);
    return c.json({ ok: true, sandbox_id: id, snapshot_ref: ref });
  });

  work.get("/snapshots", (c) => c.json({ snapshots: getManager().listSnapshots() }));

  work.post("/snapshots/:ref/restore", async (c) => {
    const ref = c.req.param("ref");
    const info = await getManager().restore(ref);
    return c.json(infoToWire(info));
  });

  work.post("/sandboxes/:id/kill", (c) => {
    const id = c.req.param("id");
    getManager().kill(id);
    return c.json({ ok: true, sandbox_id: id, action: "killed" });
  });

  work.delete("/sandboxes/:id", (c) => {
    const id = c.req.param("id");
    getManager().destroy(id);
    return c.json({ ok: true, sandbox_id: id, action: "destroyed" });
  });

  // --- agent routes (/work/agent/...) ---
  const agent = new Hono();
  agent.post("/runs", async (c) => {
    const body = (await c.req.json().catch(() => ({}))) as { prompt?: string; scripted?: boolean };
    const runId = engine.startRun(body.prompt ?? "", Boolean(body.scripted));
    return c.json(runToWire(getRunStore().get(runId)));
  });
  agent.get("/runs", (c) => c.json({ runs: getRunStore().list().map(runToWire) }));
  agent.get("/runs/:rid", (c) => {
    try {
      return c.json(runToWire(getRunStore().get(c.req.param("rid"))));
    } catch {
      return c.json({ detail: "run not found" }, 404);
    }
  });
  agent.post("/runs/:rid/cancel", (c) => {
    try {
      return c.json(runToWire(getRunStore().cancel(c.req.param("rid"))));
    } catch {
      return c.json({ detail: "run not found" }, 404);
    }
  });

  work.route("/agent", agent);
  v1.route("/work", work);
  app.route("/api/v1", v1);
  return app;
}

// Stream a file, honoring a single Range header (enough for <video>).
function serveFileWithRange(c: any, abs: string) {
  const stat = fs.statSync(abs.startsWith("\\\\?\\") ? abs : abs);
  const total = stat.size;
  const mime = guessMime(abs);
  const range = c.req.header("range");
  if (range) {
    const m = /bytes=(\d*)-(\d*)/.exec(range);
    if (m) {
      const start = m[1] ? parseInt(m[1], 10) : 0;
      const end = m[2] ? parseInt(m[2], 10) : total - 1;
      const chunk = fs.readFileSync(abs).subarray(start, end + 1);
      return new Response(chunk, {
        status: 206,
        headers: {
          "Content-Type": mime,
          "Accept-Ranges": "bytes",
          "Content-Range": `bytes ${start}-${end}/${total}`,
          "Content-Length": String(chunk.length),
        },
      });
    }
  }
  const buf = fs.readFileSync(abs);
  return new Response(buf, {
    status: 200,
    headers: { "Content-Type": mime, "Accept-Ranges": "bytes", "Content-Length": String(total) },
  });
}

function guessMime(p: string): string {
  const ext = p.toLowerCase().split(".").pop() ?? "";
  const map: Record<string, string> = {
    mp4: "video/mp4",
    webm: "video/webm",
    png: "image/png",
    jpg: "image/jpeg",
    jpeg: "image/jpeg",
    gif: "image/gif",
    json: "application/json",
    txt: "text/plain",
    html: "text/html",
  };
  return map[ext] ?? "application/octet-stream";
}
