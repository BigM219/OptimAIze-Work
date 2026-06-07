// Server entry point. Serves the API + web UI on port 8002 (shared contract).

import { serve } from "@hono/node-server";
import { getManager } from "./sandbox/manager.js";
import { buildApp } from "./api.js";

const PORT = Number(process.env.OPTIMAIZE_WORK_PORT ?? 8002);
const app = buildApp();

const server = serve({ fetch: app.fetch, port: PORT, hostname: "127.0.0.1" }, (info) => {
  console.log(`OptimAIze-Work (TS) listening on http://127.0.0.1:${info.port}`);
});

function shutdown(): void {
  console.log("Shutting down; destroying live sandboxes.");
  try {
    getManager().destroyAll();
  } catch {
    /* ignore */
  }
  server.close();
  process.exit(0);
}

process.on("SIGINT", shutdown);
process.on("SIGTERM", shutdown);
