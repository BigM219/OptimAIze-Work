// Shared domain types and JSON wire shapes (snake_case, matching the Python module).
use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SandboxQuota {
    pub cpu_rate_pct: f64,
    pub ram_bytes: i64,
    pub max_processes: i32,
    pub wall_clock_timeout_s: f64,
    pub network: String,
    pub integrity: String,
}

#[derive(Clone, Debug, Serialize)]
pub struct SandboxInfo {
    pub sandbox_id: String,
    pub backend: String,
    pub security_tier: String,
    pub state: String,
    pub workdir: String,
    pub quota: SandboxQuota,
}

#[derive(Clone, Debug, Serialize)]
pub struct ExecResult {
    pub exit_code: i32,
    pub stdout: String,
    pub stderr: String,
    pub duration_s: f64,
    pub timed_out: bool,
    pub killed_by_cap: bool,
    pub ok: bool,
}

#[derive(Clone, Debug, Serialize)]
pub struct FileEntry {
    pub path: String,
    pub is_dir: bool,
    pub size: i64,
    pub modified: f64,
}

#[derive(Clone, Debug, Serialize)]
pub struct ResourceUsage {
    pub cpu_percent: f64,
    pub ram_bytes: i64,
    pub peak_ram_bytes: i64,
    pub active_processes: i32,
    pub wall_clock_s: f64,
}

// Domain error carrying an HTTP status, mirroring the Python hierarchy.
#[derive(Debug)]
pub struct WorkError {
    pub status: u16,
    pub message: String,
}

impl WorkError {
    pub fn new(status: u16, message: impl Into<String>) -> Self {
        Self { status, message: message.into() }
    }
    pub fn backend_unavailable(m: impl Into<String>) -> Self { Self::new(501, m) }
    pub fn admission_denied(m: impl Into<String>) -> Self { Self::new(503, m) }
    pub fn not_found(m: impl Into<String>) -> Self { Self::new(404, m) }
    pub fn path_escape(m: impl Into<String>) -> Self { Self::new(400, m) }
    pub fn operation(m: impl Into<String>) -> Self { Self::new(500, m) }
}

impl std::fmt::Display for WorkError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}", self.message)
    }
}
impl std::error::Error for WorkError {}

pub type Result<T> = std::result::Result<T, WorkError>;
