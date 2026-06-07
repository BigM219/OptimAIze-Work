// Agent: tools, action parser, run store, OpenRouter client, and the scripted/
// LLM loops. Mirrors the Python agent package.

use crate::sandbox::Manager;
use serde::Serialize;
use serde_json::Value;
use std::collections::HashMap;
use std::sync::{Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};

const MAX_OBSERVATION_CHARS: usize = 4000;
const MAX_STEPS: usize = 30;

// ---------------- tools ----------------
#[derive(Clone)]
pub struct ToolCall {
    pub tool: String,
    pub args: Value,
    pub thought: String,
}

pub struct ToolResult {
    pub observation: String,
    pub is_finish: bool,
    pub output_path: Option<String>,
    pub summary: Option<String>,
    pub exit_code: Option<i32>,
    pub failed: bool,
}

fn truncate(s: &str) -> String {
    if s.chars().count() <= MAX_OBSERVATION_CHARS {
        return s.to_string();
    }
    let half = MAX_OBSERVATION_CHARS / 2;
    let head: String = s.chars().take(half).collect();
    let tail: String = s.chars().rev().take(half).collect::<Vec<_>>().into_iter().rev().collect();
    format!("{head}\n...[truncated]...\n{tail}")
}

fn arg_str(args: &Value, key: &str) -> String {
    args.get(key).and_then(|v| v.as_str()).unwrap_or("").to_string()
}

pub fn execute_tool(mgr: &Manager, sandbox_id: &str, call: &ToolCall) -> ToolResult {
    match call.tool.as_str() {
        "finish" => ToolResult {
            observation: format!("FINISHED: {}", arg_str(&call.args, "summary")),
            is_finish: true,
            output_path: Some(arg_str(&call.args, "output_path")),
            summary: Some(arg_str(&call.args, "summary")),
            exit_code: None,
            failed: false,
        },
        "run_command" => {
            let command = arg_str(&call.args, "command");
            if command.is_empty() {
                return fail("ERROR: run_command requires 'command'.");
            }
            let timeout_s = call.args.get("timeout_s").and_then(|v| v.as_f64()).unwrap_or(120.0);
            match mgr.exec(sandbox_id, &command, None, timeout_s) {
                Ok(r) => {
                    let mut flags = String::new();
                    if r.timed_out {
                        flags.push_str(" TIMED_OUT");
                    }
                    if r.killed_by_cap {
                        flags.push_str(" KILLED_BY_CAP");
                    }
                    let obs = format!(
                        "exit_code={} duration={:.3}s{}\n--- stdout ---\n{}\n--- stderr ---\n{}",
                        r.exit_code, r.duration_s, flags, r.stdout, r.stderr
                    );
                    let failed = r.exit_code != 0 || r.timed_out || r.killed_by_cap;
                    ToolResult {
                        observation: truncate(&obs),
                        is_finish: false,
                        output_path: None,
                        summary: None,
                        exit_code: Some(r.exit_code),
                        failed,
                    }
                }
                Err(e) => fail(&format!("ERROR: {e}")),
            }
        }
        "write_file" => {
            let p = arg_str(&call.args, "path");
            if p.is_empty() {
                return fail("ERROR: write_file requires 'path'.");
            }
            let content = arg_str(&call.args, "content");
            match mgr.write_file(sandbox_id, &p, &content) {
                Ok(e) => ok(&format!("wrote {} ({} bytes)", e.path, e.size)),
                Err(e) => fail(&format!("ERROR writing {p}: {e}")),
            }
        }
        "read_file" => {
            let p = arg_str(&call.args, "path");
            if p.is_empty() {
                return fail("ERROR: read_file requires 'path'.");
            }
            match mgr.read_file(sandbox_id, &p) {
                Ok(c) => ok(&truncate(&format!("--- {p} ---\n{c}"))),
                Err(e) => fail(&format!("ERROR reading {p}: {e}")),
            }
        }
        "list_files" => {
            let mut p = arg_str(&call.args, "path");
            if p.is_empty() {
                p = ".".into();
            }
            match mgr.list_dir(sandbox_id, &p) {
                Ok(entries) => {
                    let mut s = format!("--- {p} ---\n");
                    for e in entries {
                        s.push_str(&format!("{} {} ({}B)\n", if e.is_dir { "d" } else { "f" }, e.path, e.size));
                    }
                    ok(&truncate(&s))
                }
                Err(e) => fail(&format!("ERROR listing {p}: {e}")),
            }
        }
        other => fail(&format!("ERROR: unknown tool '{other}'.")),
    }
}

fn ok(obs: &str) -> ToolResult {
    ToolResult { observation: obs.into(), is_finish: false, output_path: None, summary: None, exit_code: None, failed: false }
}
fn fail(obs: &str) -> ToolResult {
    ToolResult { observation: obs.into(), is_finish: false, output_path: None, summary: None, exit_code: None, failed: true }
}

pub fn parse_action(text: &str) -> Option<ToolCall> {
    let block = extract_json_block(text)?;
    let obj: Value = serde_json::from_str(&block).ok()?;
    let tool = obj.get("tool")?.as_str()?.to_string();
    let args = obj.get("args").cloned().unwrap_or(Value::Object(Default::default()));
    let thought = obj.get("thought").and_then(|v| v.as_str()).unwrap_or("").to_string();
    Some(ToolCall { tool, args, thought })
}

fn extract_json_block(text: &str) -> Option<String> {
    let parts: Vec<&str> = text.split("```").collect();
    let mut i = 1;
    while i < parts.len() {
        let mut chunk = parts[i].trim_start();
        if chunk.to_lowercase().starts_with("json") {
            chunk = &chunk[4..];
        }
        let chunk = chunk.trim();
        if chunk.starts_with('{') {
            return Some(chunk.to_string());
        }
        i += 2;
    }
    let start = text.find('{')?;
    let end = text.rfind('}')?;
    if end > start {
        return Some(text[start..=end].to_string());
    }
    None
}

// ---------------- runs ----------------
#[derive(Clone, Serialize)]
pub struct RunStep {
    pub index: usize,
    pub timestamp: f64,
    pub thought: String,
    pub tool: String,
    pub args: Value,
    pub observation: String,
}

#[derive(Clone, Serialize)]
pub struct Run {
    pub run_id: String,
    pub prompt: String,
    pub sandbox_id: Option<String>,
    pub state: String,
    pub scripted: bool,
    pub created_at: f64,
    pub updated_at: f64,
    pub steps: Vec<RunStep>,
    pub final_output_path: Option<String>,
    pub final_summary: Option<String>,
    pub error: Option<String>,
    pub cancel_requested: bool,
}

fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_secs_f64()
}

#[derive(Clone)]
pub struct RunStore {
    runs: Arc<Mutex<HashMap<String, Run>>>,
}

impl RunStore {
    pub fn new() -> Self {
        RunStore { runs: Arc::new(Mutex::new(HashMap::new())) }
    }
    pub fn create(&self, prompt: &str, scripted: bool) -> String {
        let id = crate::sandbox::rand_id("run_");
        let run = Run {
            run_id: id.clone(),
            prompt: prompt.into(),
            sandbox_id: None,
            state: "pending".into(),
            scripted,
            created_at: now(),
            updated_at: now(),
            steps: vec![],
            final_output_path: None,
            final_summary: None,
            error: None,
            cancel_requested: false,
        };
        self.runs.lock().unwrap().insert(id.clone(), run);
        id
    }
    pub fn get(&self, id: &str) -> Option<Run> {
        self.runs.lock().unwrap().get(id).cloned()
    }
    pub fn list(&self) -> Vec<Run> {
        let mut v: Vec<Run> = self.runs.lock().unwrap().values().cloned().collect();
        v.sort_by(|a, b| b.created_at.partial_cmp(&a.created_at).unwrap());
        v
    }
    pub fn set_state(&self, id: &str, state: &str, error: Option<String>) {
        if let Some(r) = self.runs.lock().unwrap().get_mut(id) {
            r.state = state.into();
            if error.is_some() {
                r.error = error;
            }
            r.updated_at = now();
        }
    }
    pub fn set_sandbox(&self, id: &str, sandbox_id: &str) {
        if let Some(r) = self.runs.lock().unwrap().get_mut(id) {
            r.sandbox_id = Some(sandbox_id.into());
            r.updated_at = now();
        }
    }
    pub fn add_step(&self, id: &str, thought: &str, tool: &str, args: Value, observation: &str) {
        if let Some(r) = self.runs.lock().unwrap().get_mut(id) {
            let index = r.steps.len();
            r.steps.push(RunStep {
                index,
                timestamp: now(),
                thought: thought.into(),
                tool: tool.into(),
                args,
                observation: observation.into(),
            });
            r.updated_at = now();
        }
    }
    pub fn finish(&self, id: &str, summary: Option<String>, output: Option<String>) {
        if let Some(r) = self.runs.lock().unwrap().get_mut(id) {
            r.state = "succeeded".into();
            r.final_summary = summary;
            r.final_output_path = output;
            r.updated_at = now();
        }
    }
    pub fn cancel(&self, id: &str) -> Option<Run> {
        let mut g = self.runs.lock().unwrap();
        let r = g.get_mut(id)?;
        r.cancel_requested = true;
        if r.state == "pending" || r.state == "running" {
            r.state = "cancelled".into();
        }
        r.updated_at = now();
        Some(r.clone())
    }
    fn cancel_requested(&self, id: &str) -> bool {
        self.runs.lock().unwrap().get(id).map(|r| r.cancel_requested).unwrap_or(false)
    }
}

// ---------------- engine ----------------
pub struct Engine {
    pub store: RunStore,
    mgr: Arc<Manager>,
}

impl Engine {
    pub fn new(store: RunStore, mgr: Arc<Manager>) -> Self {
        Engine { store, mgr }
    }

    pub fn start_run(&self, prompt: &str, scripted: bool) -> String {
        let id = self.store.create(prompt, scripted);
        let store = self.store.clone();
        let mgr = self.mgr.clone();
        let prompt = prompt.to_string();
        let run_id = id.clone();
        std::thread::spawn(move || {
            run_worker(&store, &mgr, &run_id, &prompt, scripted);
        });
        id
    }
}

fn run_worker(store: &RunStore, mgr: &Manager, run_id: &str, prompt: &str, scripted: bool) {
    store.set_state(run_id, "running", None);
    let info = match mgr.create("process", None) {
        Ok(i) => i,
        Err(e) => {
            store.set_state(run_id, "failed", Some(e.to_string()));
            return;
        }
    };
    store.set_sandbox(run_id, &info.sandbox_id);
    if scripted {
        scripted_loop(store, mgr, run_id, &info.sandbox_id, prompt);
    } else {
        llm_loop(store, mgr, run_id, &info.sandbox_id, prompt);
    }
}

fn scripted_loop(store: &RunStore, mgr: &Manager, run_id: &str, sandbox_id: &str, prompt: &str) {
    let mut final_summary = None;
    let mut final_output = None;
    for action in scripted_actions(prompt) {
        if store.cancel_requested(run_id) {
            store.set_state(run_id, "cancelled", None);
            return;
        }
        let result = execute_tool(mgr, sandbox_id, &action);
        store.add_step(run_id, &action.thought, &action.tool, action.args.clone(), &result.observation);
        if result.failed {
            let msg = format!(
                "Command failed (exit_code={}) at step '{}'. See step log.",
                result.exit_code.unwrap_or(-1),
                action.thought
            );
            store.set_state(run_id, "failed", Some(msg));
            return;
        }
        if result.is_finish {
            final_summary = result.summary;
            final_output = result.output_path;
            break;
        }
    }
    store.finish(run_id, final_summary, final_output);
}

fn llm_loop(store: &RunStore, mgr: &Manager, run_id: &str, sandbox_id: &str, prompt: &str) {
    let client = crate::llm::OpenRouterClient::new();
    let mut messages = vec![
        serde_json::json!({"role": "system", "content": crate::prompts::system_prompt()}),
        serde_json::json!({"role": "user", "content": crate::prompts::user_prompt(prompt)}),
    ];
    for _ in 0..MAX_STEPS {
        if store.cancel_requested(run_id) {
            store.set_state(run_id, "cancelled", None);
            return;
        }
        let response = match client.chat(&messages, 2048, 0.25) {
            Ok(r) => r,
            Err(e) => {
                store.set_state(run_id, "failed", Some(e));
                return;
            }
        };
        messages.push(serde_json::json!({"role": "assistant", "content": response}));
        match parse_action(&response) {
            None => messages.push(serde_json::json!({
                "role": "user",
                "content": "Observation:\nERROR: Could not parse your action. Output exactly one JSON object in a ```json block."
            })),
            Some(call) => {
                let result = execute_tool(mgr, sandbox_id, &call);
                store.add_step(run_id, &call.thought, &call.tool, call.args.clone(), &result.observation);
                if result.is_finish {
                    store.finish(run_id, result.summary, result.output_path);
                    return;
                }
                messages.push(serde_json::json!({"role": "user", "content": format!("Observation:\n{}", result.observation)}));
            }
        }
    }
    store.set_state(run_id, "failed", Some(format!("Agent hit max_steps={MAX_STEPS} without finish().")));
}

// ---------------- scripted Remotion sequence ----------------
pub fn scripted_actions(prompt: &str) -> Vec<ToolCall> {
    let composition = include_str!("templates/AgentVideo.tsx");
    let root = include_str!("templates/Root.tsx");
    vec![
        tc("Scaffold a blank Remotion project in this sandbox workdir.", "run_command", serde_json::json!({"command": "npx --yes create-video@latest --yes --blank .", "timeout_s": 600})),
        tc("Inspect the generated src directory.", "list_files", serde_json::json!({"path": "src"})),
        tc("Author the main Remotion composition.", "write_file", serde_json::json!({"path": "src/AgentVideo.tsx", "content": composition})),
        tc("Register the composition as id=Video.", "write_file", serde_json::json!({"path": "src/Root.tsx", "content": root})),
        tc("Install project dependencies (create-video only copies the template).", "run_command", serde_json::json!({"command": "npm install --no-audit --no-fund", "timeout_s": 1200})),
        tc("Render the mp4 output for browser preview.", "run_command", serde_json::json!({"command": "npx --no-install remotion render Video out/video.mp4", "timeout_s": 1200})),
        tc("Verify rendered output exists.", "list_files", serde_json::json!({"path": "out"})),
        tc("The video has been rendered successfully.", "finish", serde_json::json!({"summary": format!("Rendered a Remotion demo video for: {prompt}"), "output_path": "out/video.mp4"})),
    ]
}

fn tc(thought: &str, tool: &str, args: Value) -> ToolCall {
    ToolCall { tool: tool.into(), args, thought: thought.into() }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_fenced_json() {
        let call = parse_action("Here:\n```json\n{\"thought\":\"x\",\"tool\":\"list_files\",\"args\":{\"path\":\"src\"}}\n```").unwrap();
        assert_eq!(call.tool, "list_files");
        assert_eq!(call.args.get("path").unwrap().as_str().unwrap(), "src");
    }

    #[test]
    fn parse_bare_json() {
        let call = parse_action(r#"{"thought":"x","tool":"list_files","args":{"path":"src"}}"#).unwrap();
        assert_eq!(call.tool, "list_files");
        assert_eq!(call.args.get("path").unwrap().as_str().unwrap(), "src");
    }

    #[test]
    fn parse_none_when_absent() {
        assert!(parse_action("no json here").is_none());
    }

    #[test]
    fn scripted_shape() {
        let actions = scripted_actions("make a video");
        assert_eq!(actions[0].tool, "run_command");
        assert!(actions.iter().any(|a| a.tool == "run_command"
            && a.args.get("command").and_then(|c| c.as_str()).map(|c| c.contains("remotion render")).unwrap_or(false)));
        assert_eq!(actions.last().unwrap().tool, "finish");
    }
}
