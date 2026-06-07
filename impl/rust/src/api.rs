// HTTP API (axum): reproduces the Python routes exactly (snake_case wire format,
// /api/v1 paths, status codes). Optional X-API-Key auth; CORS; HTTP Range for raw.

use crate::agent::{Engine, RunStore};
use crate::sandbox::Manager;
use crate::types::{SandboxQuota, WorkError};
use axum::{
    body::Body,
    extract::{Path, Query, State},
    http::{HeaderMap, HeaderValue, StatusCode},
    response::{Html, IntoResponse, Response},
    routing::{get, post},
    Json, Router,
};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::sync::Arc;

const SERVICE: &str = "OptimAIze Work API";
const VERSION: &str = "0.1.0";

#[derive(Clone)]
pub struct AppState {
    pub mgr: Arc<Manager>,
    pub engine: Arc<Engine>,
    pub store: RunStore,
    pub web_dir: String,
}

fn err_response(e: &WorkError) -> Response {
    (StatusCode::from_u16(e.status).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR),
     Json(json!({"detail": e.message})))
        .into_response()
}

fn check_key(headers: &HeaderMap) -> Result<(), Response> {
    let expected = std::env::var("OPTIMAIZE_API_KEY").unwrap_or_default();
    let expected = expected.trim();
    if expected.is_empty() {
        return Ok(());
    }
    let got = headers.get("x-api-key").and_then(|v| v.to_str().ok()).unwrap_or("");
    if got != expected {
        return Err((StatusCode::UNAUTHORIZED, Json(json!({"detail": "Missing or invalid API key."}))).into_response());
    }
    Ok(())
}

pub fn router(state: AppState) -> Router {
    Router::new()
        .route("/health", get(|| async { Json(json!({"ok": true, "service": SERVICE, "version": VERSION})) }))
        .route("/", get(serve_ui))
        .route("/api/v1/health", get(|| async {
            Json(json!({"ok": true, "service": SERVICE, "version": VERSION, "platform": "win32", "default_backend": "process"}))
        }))
        .route("/api/v1/work/backends", get(backends))
        .route("/api/v1/work/runtime-config", get(runtime_config))
        .route("/api/v1/work/sandboxes", get(list_sandboxes).post(create_sandbox))
        .route("/api/v1/work/sandboxes/:id", get(get_sandbox).delete(destroy_sandbox))
        .route("/api/v1/work/sandboxes/:id/exec", post(exec))
        .route("/api/v1/work/sandboxes/:id/usage", get(usage))
        .route("/api/v1/work/sandboxes/:id/files", get(list_files).post(write_file).delete(delete_file))
        .route("/api/v1/work/sandboxes/:id/files/content", get(file_content))
        .route("/api/v1/work/sandboxes/:id/files/raw", get(file_raw))
        .route("/api/v1/work/sandboxes/:id/snapshot", post(snapshot))
        .route("/api/v1/work/sandboxes/:id/kill", post(kill))
        .route("/api/v1/work/snapshots", get(list_snapshots))
        .route("/api/v1/work/snapshots/:reff/restore", post(restore))
        .route("/api/v1/work/agent/runs", get(list_runs).post(create_run))
        .route("/api/v1/work/agent/runs/:rid", get(get_run))
        .route("/api/v1/work/agent/runs/:rid/cancel", post(cancel_run))
        .layer(axum::middleware::from_fn(cors_mw))
        .with_state(state)
}

async fn cors_mw(req: axum::extract::Request, next: axum::middleware::Next) -> Response {
    if req.method() == axum::http::Method::OPTIONS {
        let mut r = StatusCode::NO_CONTENT.into_response();
        add_cors(r.headers_mut());
        return r;
    }
    let mut resp = next.run(req).await;
    add_cors(resp.headers_mut());
    resp
}

fn add_cors(h: &mut HeaderMap) {
    h.insert("Access-Control-Allow-Origin", HeaderValue::from_static("*"));
    h.insert("Access-Control-Allow-Methods", HeaderValue::from_static("GET,POST,DELETE,OPTIONS"));
    h.insert("Access-Control-Allow-Headers", HeaderValue::from_static("*"));
}

async fn serve_ui(State(s): State<AppState>) -> Response {
    match std::fs::read_to_string(format!("{}/index.html", s.web_dir)) {
        Ok(html) => Html(html).into_response(),
        Err(_) => "OptimAIze-Work (Rust). Web UI not found.".into_response(),
    }
}

async fn backends(State(s): State<AppState>) -> Response {
    Json(json!({"backends": s.mgr.list_backends()})).into_response()
}

async fn runtime_config(State(s): State<AppState>) -> Response {
    Json(json!({"policy": s.mgr.policy()})).into_response()
}

async fn list_sandboxes(State(s): State<AppState>, headers: HeaderMap) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    Json(json!({
        "sandboxes": s.mgr.list(),
        "live": s.mgr.live_count(),
        "max": s.mgr.policy().max_concurrent_sandboxes,
    })).into_response()
}

async fn create_sandbox(State(s): State<AppState>, headers: HeaderMap, body: Option<Json<Value>>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    let body = body.map(|b| b.0).unwrap_or(json!({}));
    let backend = body.get("backend").and_then(|v| v.as_str()).unwrap_or("process");
    let quota = body.get("quota").and_then(|q| {
        let base = s.mgr.policy().default_quota();
        Some(SandboxQuota {
            cpu_rate_pct: q.get("cpu_rate_pct").and_then(|v| v.as_f64()).unwrap_or(base.cpu_rate_pct),
            ram_bytes: q.get("ram_bytes").and_then(|v| v.as_i64()).unwrap_or(base.ram_bytes),
            max_processes: q.get("max_processes").and_then(|v| v.as_i64()).map(|v| v as i32).unwrap_or(base.max_processes),
            wall_clock_timeout_s: q.get("wall_clock_timeout_s").and_then(|v| v.as_f64()).unwrap_or(base.wall_clock_timeout_s),
            network: q.get("network").and_then(|v| v.as_str()).unwrap_or(&base.network).to_string(),
            integrity: q.get("integrity").and_then(|v| v.as_str()).unwrap_or(&base.integrity).to_string(),
        })
    });
    match s.mgr.create(backend, quota) {
        Ok(info) => Json(info).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn get_sandbox(State(s): State<AppState>, headers: HeaderMap, Path(id): Path<String>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    match s.mgr.get(&id) {
        Ok(info) => Json(info).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn destroy_sandbox(State(s): State<AppState>, headers: HeaderMap, Path(id): Path<String>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    match s.mgr.destroy(&id) {
        Ok(()) => Json(json!({"ok": true, "sandbox_id": id, "action": "destroyed"})).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn exec(State(s): State<AppState>, headers: HeaderMap, Path(id): Path<String>, Json(body): Json<Value>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    if let Err(e) = s.mgr.get(&id) { return err_response(&e); }
    let command = match body.get("command") {
        Some(Value::String(c)) => c.clone(),
        Some(Value::Array(a)) => a.iter().filter_map(|v| v.as_str()).collect::<Vec<_>>().join(" "),
        _ => String::new(),
    };
    let cwd = body.get("cwd").and_then(|v| v.as_str());
    let timeout = body.get("timeout_s").and_then(|v| v.as_f64()).unwrap_or(0.0);
    match s.mgr.exec(&id, &command, cwd, timeout) {
        Ok(r) => Json(r).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn usage(State(s): State<AppState>, headers: HeaderMap, Path(id): Path<String>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    match s.mgr.usage(&id) {
        Ok(u) => Json(u).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn list_files(State(s): State<AppState>, headers: HeaderMap, Path(id): Path<String>, Query(q): Query<HashMap<String, String>>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    let path = q.get("path").map(|s| s.as_str()).unwrap_or(".");
    match s.mgr.list_dir(&id, path) {
        Ok(entries) => Json(json!({"entries": entries})).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn write_file(State(s): State<AppState>, headers: HeaderMap, Path(id): Path<String>, Json(body): Json<Value>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    let path = body.get("path").and_then(|v| v.as_str()).unwrap_or("");
    let content = body.get("content").and_then(|v| v.as_str()).unwrap_or("");
    match s.mgr.write_file(&id, path, content) {
        Ok(entry) => Json(entry).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn delete_file(State(s): State<AppState>, headers: HeaderMap, Path(id): Path<String>, Query(q): Query<HashMap<String, String>>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    let Some(path) = q.get("path") else {
        return (StatusCode::BAD_REQUEST, Json(json!({"detail": "path is required"}))).into_response();
    };
    match s.mgr.remove(&id, path) {
        Ok(()) => Json(json!({"ok": true, "removed": path})).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn file_content(State(s): State<AppState>, headers: HeaderMap, Path(id): Path<String>, Query(q): Query<HashMap<String, String>>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    let Some(path) = q.get("path") else {
        return (StatusCode::BAD_REQUEST, Json(json!({"detail": "path is required"}))).into_response();
    };
    match s.mgr.read_file(&id, path) {
        Ok(content) => Json(json!({"path": path, "content": content})).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn file_raw(State(s): State<AppState>, headers: HeaderMap, Path(id): Path<String>, Query(q): Query<HashMap<String, String>>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    let Some(path) = q.get("path") else {
        return (StatusCode::BAD_REQUEST, Json(json!({"detail": "path is required"}))).into_response();
    };
    let abs = match s.mgr.raw_path(&id, path) {
        Ok(p) => p,
        Err(e) => return err_response(&e),
    };
    let data = match std::fs::read(crate::jail::long_path(&abs)) {
        Ok(d) => d,
        Err(e) => return err_response(&WorkError::operation(format!("read: {e}"))),
    };
    let total = data.len();
    let mime = mime_guess::from_path(&abs).first_or_octet_stream().to_string();

    if let Some(range) = headers.get("range").and_then(|v| v.to_str().ok()) {
        if let Some(rest) = range.strip_prefix("bytes=") {
            let mut it = rest.splitn(2, '-');
            let start: usize = it.next().unwrap_or("0").parse().unwrap_or(0);
            let end: usize = it.next().filter(|s| !s.is_empty()).and_then(|s| s.parse().ok()).unwrap_or(total - 1);
            let end = end.min(total - 1);
            if start <= end {
                let chunk = data[start..=end].to_vec();
                return Response::builder()
                    .status(StatusCode::PARTIAL_CONTENT)
                    .header("Content-Type", mime)
                    .header("Accept-Ranges", "bytes")
                    .header("Content-Range", format!("bytes {start}-{end}/{total}"))
                    .header("Content-Length", chunk.len().to_string())
                    .body(Body::from(chunk))
                    .unwrap();
            }
        }
    }
    Response::builder()
        .status(StatusCode::OK)
        .header("Content-Type", mime)
        .header("Accept-Ranges", "bytes")
        .header("Content-Length", total.to_string())
        .body(Body::from(data))
        .unwrap()
}

async fn snapshot(State(s): State<AppState>, headers: HeaderMap, Path(id): Path<String>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    if let Err(e) = s.mgr.get(&id) { return err_response(&e); }
    match s.mgr.snapshot(&id) {
        Ok(reff) => Json(json!({"ok": true, "sandbox_id": id, "snapshot_ref": reff})).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn list_snapshots(State(s): State<AppState>, headers: HeaderMap) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    Json(json!({"snapshots": s.mgr.list_snapshots()})).into_response()
}

async fn restore(State(s): State<AppState>, headers: HeaderMap, Path(reff): Path<String>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    match s.mgr.restore(&reff) {
        Ok(info) => Json(info).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn kill(State(s): State<AppState>, headers: HeaderMap, Path(id): Path<String>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    match s.mgr.kill(&id) {
        Ok(()) => Json(json!({"ok": true, "sandbox_id": id, "action": "killed"})).into_response(),
        Err(e) => err_response(&e),
    }
}

async fn create_run(State(s): State<AppState>, headers: HeaderMap, body: Option<Json<Value>>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    let body = body.map(|b| b.0).unwrap_or(json!({}));
    let prompt = body.get("prompt").and_then(|v| v.as_str()).unwrap_or("");
    let scripted = body.get("scripted").and_then(|v| v.as_bool()).unwrap_or(false);
    let rid = s.engine.start_run(prompt, scripted);
    match s.store.get(&rid) {
        Some(run) => Json(run).into_response(),
        None => (StatusCode::INTERNAL_SERVER_ERROR, Json(json!({"detail": "run not created"}))).into_response(),
    }
}

async fn list_runs(State(s): State<AppState>, headers: HeaderMap) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    Json(json!({"runs": s.store.list()})).into_response()
}

async fn get_run(State(s): State<AppState>, headers: HeaderMap, Path(rid): Path<String>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    match s.store.get(&rid) {
        Some(run) => Json(run).into_response(),
        None => (StatusCode::NOT_FOUND, Json(json!({"detail": "run not found"}))).into_response(),
    }
}

async fn cancel_run(State(s): State<AppState>, headers: HeaderMap, Path(rid): Path<String>) -> Response {
    if let Err(r) = check_key(&headers) { return r; }
    match s.store.cancel(&rid) {
        Some(run) => Json(run).into_response(),
        None => (StatusCode::NOT_FOUND, Json(json!({"detail": "run not found"}))).into_response(),
    }
}
