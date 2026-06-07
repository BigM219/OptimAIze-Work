// Minimal OpenRouter chat-completions client using the built-in fetch.
// Mirrors the Python llm_client: env/.env config, 429/5xx backoff, choices guard.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const RETRY_CODES = new Set([429, 500, 502, 503, 529]);

export class LLMConfigError extends Error {}
export class LLMUnavailable extends Error {}

function loadDotenv(): Record<string, string> {
  // impl/ts/src/agent/llm-client.ts -> impl/ts/.env
  const here = path.dirname(fileURLToPath(import.meta.url));
  const envPath = path.resolve(here, "..", "..", ".env");
  const out: Record<string, string> = {};
  try {
    const text = fs.readFileSync(envPath, "utf-8");
    for (const line of text.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#")) continue;
      const eq = trimmed.indexOf("=");
      if (eq === -1) continue;
      out[trimmed.slice(0, eq).trim()] = trimmed.slice(eq + 1).trim();
    }
  } catch {
    /* no .env is fine */
  }
  return out;
}

interface ChatMessage {
  role: string;
  content: string;
}

export class OpenRouterClient {
  private apiKey: string;
  private baseUrl: string;
  readonly model: string;

  constructor(opts: { model?: string } = {}) {
    const dotenv = loadDotenv();
    const pick = (name: string, fallback = ""): string =>
      process.env[name] ?? dotenv[name] ?? fallback;
    this.apiKey = pick("OPENROUTER_API_KEY");
    this.baseUrl = pick("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").replace(/\/+$/, "");
    this.model = opts.model ?? pick("OPENROUTER_MODEL", "openai/gpt-4o-mini");
  }

  isConfigured(): boolean {
    return Boolean(this.apiKey) && this.apiKey !== "REPLACE_WITH_YOUR_OPENROUTER_KEY";
  }

  async chat(
    messages: ChatMessage[],
    opts: { maxTokens?: number; temperature?: number; maxRetries?: number; timeoutS?: number } = {},
  ): Promise<string> {
    if (!this.isConfigured()) {
      throw new LLMConfigError("No OPENROUTER_API_KEY configured (set it in impl/ts/.env).");
    }
    const maxRetries = opts.maxRetries ?? 4;
    const timeoutS = opts.timeoutS ?? 120;
    const body = JSON.stringify({
      model: this.model,
      messages,
      max_tokens: opts.maxTokens ?? 2048,
      temperature: opts.temperature ?? 0.3,
    });

    let lastErr = "";
    for (let attempt = 0; attempt < maxRetries; attempt++) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), timeoutS * 1000);
      try {
        const resp = await fetch(`${this.baseUrl}/chat/completions`, {
          method: "POST",
          headers: {
            Authorization: `Bearer ${this.apiKey}`,
            "Content-Type": "application/json",
            "HTTP-Referer": "https://optimaize.local/work",
            "X-Title": "OptimAIze-Work",
          },
          body,
          signal: controller.signal,
        });
        clearTimeout(timer);
        if (!resp.ok) {
          const detail = (await resp.text()).slice(0, 200);
          lastErr = `HTTP ${resp.status}: ${detail}`;
          if (RETRY_CODES.has(resp.status)) {
            await sleep(Math.min(2 ** attempt * 2, 20));
            continue;
          }
          throw new LLMUnavailable(`LLM ${lastErr}`);
        }
        const data = (await resp.json()) as { choices?: Array<{ message?: { content?: string } }> };
        const content = data.choices?.[0]?.message?.content;
        if (typeof content !== "string") {
          throw new LLMUnavailable(`LLM returned an invalid response body: ${JSON.stringify(data).slice(0, 500)}`);
        }
        return content;
      } catch (e) {
        clearTimeout(timer);
        if (e instanceof LLMUnavailable) throw e;
        lastErr = String(e);
        await sleep(Math.min(2 ** attempt * 2, 20));
      }
    }
    throw new LLMUnavailable(`LLM unreachable after ${maxRetries} attempts: ${lastErr}`);
  }
}

function sleep(seconds: number): Promise<void> {
  return new Promise((r) => setTimeout(r, seconds * 1000));
}
