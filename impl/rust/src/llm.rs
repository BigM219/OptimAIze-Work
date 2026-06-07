// OpenRouter chat-completions client using ureq. Mirrors llm_client.py:
// env/.env config, 429/5xx backoff, choices validation.
use serde_json::Value;
use std::collections::HashMap;

fn load_dotenv() -> HashMap<String, String> {
    let mut out = HashMap::new();
    // exe-dir/.env, then ./.env
    let mut candidates = vec![];
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            candidates.push(dir.join(".env"));
        }
    }
    candidates.push(std::path::PathBuf::from(".env"));
    for p in candidates {
        if let Ok(text) = std::fs::read_to_string(&p) {
            for line in text.lines() {
                let line = line.trim();
                if line.is_empty() || line.starts_with('#') {
                    continue;
                }
                if let Some(eq) = line.find('=') {
                    out.insert(line[..eq].trim().to_string(), line[eq + 1..].trim().to_string());
                }
            }
            break;
        }
    }
    out
}

pub struct OpenRouterClient {
    api_key: String,
    base_url: String,
    pub model: String,
}

impl OpenRouterClient {
    pub fn new() -> Self {
        let dot = load_dotenv();
        let pick = |name: &str, fallback: &str| -> String {
            std::env::var(name)
                .ok()
                .filter(|v| !v.is_empty())
                .or_else(|| dot.get(name).cloned())
                .filter(|v| !v.is_empty())
                .unwrap_or_else(|| fallback.to_string())
        };
        OpenRouterClient {
            api_key: pick("OPENROUTER_API_KEY", ""),
            base_url: pick("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
                .trim_end_matches('/')
                .to_string(),
            model: pick("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        }
    }

    fn is_configured(&self) -> bool {
        !self.api_key.is_empty() && self.api_key != "REPLACE_WITH_YOUR_OPENROUTER_KEY"
    }

    pub fn chat(&self, messages: &[Value], max_tokens: u32, temperature: f64) -> Result<String, String> {
        if !self.is_configured() {
            return Err("No OPENROUTER_API_KEY configured (set it in impl/rust/.env).".into());
        }
        let body = serde_json::json!({
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        });
        let retry_codes = [429u16, 500, 502, 503, 529];
        let mut last_err = String::new();
        for attempt in 0..4 {
            let resp = ureq::post(&format!("{}/chat/completions", self.base_url))
                .set("Authorization", &format!("Bearer {}", self.api_key))
                .set("Content-Type", "application/json")
                .set("HTTP-Referer", "https://optimaize.local/work")
                .set("X-Title", "OptimAIze-Work")
                .timeout(std::time::Duration::from_secs(120))
                .send_json(body.clone());
            match resp {
                Ok(r) => {
                    let data: Value = r.into_json().map_err(|e| e.to_string())?;
                    if let Some(c) = data
                        .get("choices")
                        .and_then(|c| c.get(0))
                        .and_then(|c| c.get("message"))
                        .and_then(|m| m.get("content"))
                        .and_then(|c| c.as_str())
                    {
                        return Ok(c.to_string());
                    }
                    return Err(format!("LLM returned an invalid response body: {}", data.to_string().chars().take(500).collect::<String>()));
                }
                Err(ureq::Error::Status(code, r)) => {
                    let detail = r.into_string().unwrap_or_default();
                    last_err = format!("HTTP {code}: {}", detail.chars().take(200).collect::<String>());
                    if retry_codes.contains(&code) {
                        std::thread::sleep(std::time::Duration::from_secs(((1 << attempt) * 2).min(20)));
                        continue;
                    }
                    return Err(format!("LLM {last_err}"));
                }
                Err(e) => {
                    last_err = e.to_string();
                    std::thread::sleep(std::time::Duration::from_secs(((1 << attempt) * 2).min(20)));
                }
            }
        }
        Err(format!("LLM unreachable after 4 attempts: {last_err}"))
    }
}
