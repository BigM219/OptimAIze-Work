// Resource governance: dev ~= 50% / prod ~= 80%. Mirrors the Python resource_policy.
use crate::types::SandboxQuota;
use serde::Serialize;

const MIN_RAM_BYTES_PER_SANDBOX: i64 = 256 * 1024 * 1024;
const MIN_CPU_RATE_PCT: f64 = 5.0;

fn profile_target(profile: &str) -> f64 {
    match profile {
        "prod" => 0.80,
        _ => 0.50,
    }
}

pub fn resolve_profile() -> String {
    match std::env::var("OPTIMAIZE_ENV").unwrap_or_default().trim().to_lowercase().as_str() {
        "prod" | "production" => "prod".into(),
        _ => "dev".into(),
    }
}

fn default_max_sandboxes(profile: &str) -> i32 {
    if profile == "prod" { 4 } else { 2 }
}

fn max_sandboxes(profile: &str) -> i32 {
    if let Ok(v) = std::env::var("OPTIMAIZE_WORK_MAX_SANDBOXES") {
        if let Ok(n) = v.parse::<i32>() {
            if n >= 1 {
                return n;
            }
        }
    }
    default_max_sandboxes(profile)
}

fn physical_cores() -> i32 {
    // available_parallelism is logical; assume 2-way SMT like the Python fallback.
    let logical = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(2) as i32;
    (logical / 2).max(1)
}

#[derive(Clone, Debug, Serialize)]
pub struct Policy {
    pub profile: String,
    pub target_pct: f64,
    pub physical_cores: i32,
    pub total_ram_gb: f64,
    pub available_ram_gb: f64,
    pub max_concurrent_sandboxes: i32,
    pub cpu_budget_pct: f64,
    pub ram_budget_bytes: i64,
    pub per_sandbox_cpu_pct: f64,
    pub per_sandbox_ram_bytes: i64,
}

fn round2(f: f64) -> f64 {
    (f * 100.0).round() / 100.0
}

pub fn get_policy(profile: Option<&str>) -> Policy {
    let profile = profile.map(|s| s.to_string()).unwrap_or_else(resolve_profile);
    let target = profile_target(&profile);
    let cores = physical_cores();
    let (total_ram, avail_ram) = crate::winapi::mem_gb();
    let max_n = max_sandboxes(&profile);

    let cpu_budget = round2(100.0 * target);
    let ram_budget = (total_ram * target * 1024.0 * 1024.0 * 1024.0) as i64;
    let per_cpu = round2(cpu_budget / max_n as f64).max(MIN_CPU_RATE_PCT);
    let per_ram = (ram_budget / max_n as i64).max(MIN_RAM_BYTES_PER_SANDBOX);

    Policy {
        profile,
        target_pct: target,
        physical_cores: cores,
        total_ram_gb: round2(total_ram),
        available_ram_gb: round2(avail_ram),
        max_concurrent_sandboxes: max_n,
        cpu_budget_pct: cpu_budget,
        ram_budget_bytes: ram_budget,
        per_sandbox_cpu_pct: per_cpu,
        per_sandbox_ram_bytes: per_ram,
    }
}

impl Policy {
    pub fn default_quota(&self) -> SandboxQuota {
        SandboxQuota {
            cpu_rate_pct: self.per_sandbox_cpu_pct,
            ram_bytes: self.per_sandbox_ram_bytes,
            max_processes: 64,
            wall_clock_timeout_s: 300.0,
            network: "none".into(),
            integrity: "low".into(),
        }
    }
}

pub struct Admission {
    pub ok: bool,
    pub reason: String,
}

pub fn check_admission(requested_ram: i64, live: i32, p: &Policy) -> Admission {
    if live >= p.max_concurrent_sandboxes {
        return Admission { ok: false, reason: format!("Concurrency cap reached for the {} profile.", p.profile) };
    }
    if requested_ram > p.ram_budget_bytes {
        return Admission { ok: false, reason: format!("Requested RAM exceeds the {} budget.", p.profile) };
    }
    let avail = (p.available_ram_gb * 1024.0 * 1024.0 * 1024.0) as i64;
    if requested_ram > avail {
        return Admission { ok: false, reason: "Not enough free RAM right now.".into() };
    }
    Admission { ok: true, reason: format!("OK within {} budget.", p.profile) }
}
