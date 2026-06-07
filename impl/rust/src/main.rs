// OptimAIze-Work (Rust) entry point. Serves the API + web UI on port 8002.

mod agent;
mod api;
mod jail;
mod llm;
mod policy;
mod prompts;
mod sandbox;
mod snapshot;
mod types;
mod winapi;

use std::sync::Arc;

#[tokio::main]
async fn main() {
    let port = std::env::var("OPTIMAIZE_WORK_PORT").unwrap_or_else(|_| "8002".into());

    // Web UI: next to the executable, else ./web (cargo run).
    let mut web_dir = "web".to_string();
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let cand = dir.join("web");
            if cand.exists() {
                web_dir = cand.to_string_lossy().to_string();
            }
        }
    }

    let mgr = Arc::new(sandbox::Manager::new());
    let store = agent::RunStore::new();
    let engine = Arc::new(agent::Engine::new(store.clone(), mgr.clone()));
    let state = api::AppState { mgr: mgr.clone(), engine, store, web_dir };

    let app = api::router(state);
    let addr = format!("127.0.0.1:{port}");
    let listener = tokio::net::TcpListener::bind(&addr).await.expect("bind");
    println!("OptimAIze-Work (Rust) listening on http://{addr}");

    // Best-effort cleanup on Ctrl-C.
    let mgr_for_signal = mgr.clone();
    tokio::spawn(async move {
        let _ = tokio::signal::ctrl_c().await;
        println!("Shutting down; destroying live sandboxes.");
        mgr_for_signal.destroy_all();
        std::process::exit(0);
    });

    axum::serve(listener, app).await.expect("serve");
}
