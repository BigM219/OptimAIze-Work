// Process sandbox backend + manager + snapshot/restore. Mirrors the Python
// implementation. Rust (like Go) can spawn CREATE_SUSPENDED, so it does the
// full cage-before-execute sequence.

use crate::jail::{long_path, long_path_for_new, resolve_in_jail};
use crate::policy::{self, Policy};
use crate::types::*;
use crate::winapi;
use std::collections::HashMap;
use std::io::{Read, Write};
use std::os::windows::process::CommandExt;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::Instant;

struct LiveSandbox {
    workdir: String,
    quota: SandboxQuota,
    job: Option<winapi::JobObject>,
    created_at: Instant,
    peak_ram: i64,
}

pub struct Manager {
    root: PathBuf,
    snapshots_root: PathBuf,
    live: Mutex<HashMap<String, Arc<Mutex<LiveSandbox>>>>,
    infos: Mutex<HashMap<String, SandboxInfo>>,
}

fn default_sandbox_root() -> PathBuf {
    if let Ok(v) = std::env::var("OPTIMAIZE_WORK_SANDBOX_ROOT") {
        return PathBuf::from(v);
    }
    let home = std::env::var("USERPROFILE")
        .or_else(|_| std::env::var("HOME"))
        .unwrap_or_else(|_| ".".into());
    PathBuf::from(home).join(".optimaize-work").join("sandboxes")
}

pub fn rand_id(prefix: &str) -> String {
    use rand::Rng;
    let mut rng = rand::thread_rng();
    let bytes: [u8; 6] = rng.gen();
    let hex: String = bytes.iter().map(|b| format!("{b:02x}")).collect();
    format!("{prefix}{hex}")
}

impl Manager {
    pub fn new() -> Self {
        let root = default_sandbox_root();
        let snapshots_root = root.parent().unwrap_or(&root).join("snapshots");
        Manager {
            root,
            snapshots_root,
            live: Mutex::new(HashMap::new()),
            infos: Mutex::new(HashMap::new()),
        }
    }

    pub fn policy(&self) -> Policy {
        policy::get_policy(None)
    }

    pub fn live_count(&self) -> i32 {
        self.live.lock().unwrap().len() as i32
    }

    pub fn list_backends(&self) -> Vec<serde_json::Value> {
        let entries = [
            ("process", "process", true, false),
            ("windows-sandbox", "vm", false, true),
            ("wsl", "container", false, true),
            ("e2b", "remote", false, true),
        ];
        entries
            .iter()
            .map(|(name, tier, avail, net)| {
                serde_json::json!({
                    "name": name,
                    "security_tier": tier,
                    "available": avail,
                    "network_isolation": net,
                    "filesystem_isolation": true,
                    "default": *name == "process",
                })
            })
            .collect()
    }

    pub fn create(&self, backend: &str, quota: Option<SandboxQuota>) -> Result<SandboxInfo> {
        let backend = if backend.is_empty() { "process" } else { backend };
        if backend.to_lowercase() != "process" {
            return Err(WorkError::backend_unavailable(format!(
                "Backend '{backend}' is registered but not available on this host."
            )));
        }
        let pol = self.policy();
        let quota = quota.unwrap_or_else(|| pol.default_quota());

        {
            let live = self.live.lock().unwrap();
            let adm = policy::check_admission(quota.ram_bytes, live.len() as i32, &pol);
            if !adm.ok {
                return Err(WorkError::admission_denied(adm.reason));
            }
        }

        let sid = rand_id("sbx_");
        let workdir = self.root.join(&sid);
        std::fs::create_dir_all(&workdir)
            .map_err(|e| WorkError::operation(format!("mkdir workdir: {e}")))?;
        let workdir_str = workdir.to_string_lossy().to_string();

        let info = SandboxInfo {
            sandbox_id: sid.clone(),
            backend: "process".into(),
            security_tier: "process".into(),
            state: "created".into(),
            workdir: workdir_str.clone(),
            quota: quota.clone(),
        };
        let live = LiveSandbox {
            workdir: workdir_str,
            quota,
            job: None,
            created_at: Instant::now(),
            peak_ram: 0,
        };
        self.live.lock().unwrap().insert(sid.clone(), Arc::new(Mutex::new(live)));
        self.infos.lock().unwrap().insert(sid.clone(), info.clone());
        Ok(info)
    }

    fn live_of(&self, id: &str) -> Result<Arc<Mutex<LiveSandbox>>> {
        self.live
            .lock()
            .unwrap()
            .get(id)
            .cloned()
            .ok_or_else(|| WorkError::not_found(format!("Sandbox not found: {id}")))
    }

    pub fn get(&self, id: &str) -> Result<SandboxInfo> {
        self.infos
            .lock()
            .unwrap()
            .get(id)
            .cloned()
            .ok_or_else(|| WorkError::not_found(format!("Sandbox not found: {id}")))
    }

    pub fn list(&self) -> Vec<SandboxInfo> {
        self.infos.lock().unwrap().values().cloned().collect()
    }

    pub fn kill(&self, id: &str) -> Result<()> {
        let sbx = self.live_of(id)?;
        if let Some(job) = &sbx.lock().unwrap().job {
            job.terminate();
        }
        Ok(())
    }

    pub fn destroy(&self, id: &str) -> Result<()> {
        let info = self.get(id)?;
        if let Some(sbx) = self.live.lock().unwrap().remove(id) {
            let mut s = sbx.lock().unwrap();
            if let Some(job) = &s.job {
                job.terminate();
            }
            s.job = None; // drop closes the handle (kill-on-job-close)
        }
        self.infos.lock().unwrap().remove(id);
        let _ = std::fs::remove_dir_all(long_path(std::path::Path::new(&info.workdir)));
        Ok(())
    }

    pub fn destroy_all(&self) {
        let ids: Vec<String> = self.infos.lock().unwrap().keys().cloned().collect();
        for id in ids {
            let _ = self.destroy(&id);
        }
    }

    fn ensure_job(&self, sbx: &mut LiveSandbox) {
        if sbx.job.is_some() {
            return;
        }
        if let Ok(job) = winapi::JobObject::new() {
            if job
                .configure(sbx.quota.ram_bytes, sbx.quota.max_processes, sbx.quota.cpu_rate_pct)
                .is_ok()
            {
                sbx.job = Some(job);
            }
        }
    }

    pub fn exec(
        &self,
        id: &str,
        command: &str,
        cwd: Option<&str>,
        timeout_s: f64,
    ) -> Result<ExecResult> {
        let arc = self.live_of(id)?;
        let (workdir, quota_timeout, ram_cap) = {
            let s = arc.lock().unwrap();
            (s.workdir.clone(), s.quota.wall_clock_timeout_s, s.quota.ram_bytes)
        };
        let run_cwd = match cwd {
            Some(c) if !c.is_empty() => resolve_in_jail(&workdir, c)?.to_string_lossy().to_string(),
            _ => workdir.clone(),
        };
        let effective_timeout = if timeout_s > 0.0 { timeout_s } else { quota_timeout };

        let started = Instant::now();
        let mut child = Command::new("cmd.exe")
            .arg("/c")
            .arg(command)
            .current_dir(&run_cwd)
            .creation_flags(winapi::SUSPENDED_CREATION_FLAGS)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .stdin(Stdio::null())
            .spawn()
            .map_err(|e| WorkError::operation(format!("spawn: {e}")))?;

        // Cage BEFORE the child runs any instruction.
        let pid = child.id();
        {
            let mut s = arc.lock().unwrap();
            self.ensure_job(&mut s);
            if let Some(job) = &s.job {
                match job.assign_pid(pid) {
                    Ok(h) => {
                        let _ = winapi::resume_process(h);
                        winapi::close_handle(h);
                    }
                    Err(_) => winapi::resume_pid(pid),
                }
            } else {
                winapi::resume_pid(pid);
            }
        }

        // Capture output on threads; enforce timeout via a wait loop.
        let mut stdout_pipe = child.stdout.take().unwrap();
        let mut stderr_pipe = child.stderr.take().unwrap();
        let out_handle = std::thread::spawn(move || {
            let mut buf = Vec::new();
            let _ = stdout_pipe.read_to_end(&mut buf);
            String::from_utf8_lossy(&buf).to_string()
        });
        let err_handle = std::thread::spawn(move || {
            let mut buf = Vec::new();
            let _ = stderr_pipe.read_to_end(&mut buf);
            String::from_utf8_lossy(&buf).to_string()
        });

        let mut timed_out = false;
        let exit_code;
        loop {
            match child.try_wait() {
                Ok(Some(status)) => {
                    exit_code = status.code().unwrap_or(-1);
                    break;
                }
                Ok(None) => {
                    if effective_timeout > 0.0 && started.elapsed().as_secs_f64() > effective_timeout {
                        timed_out = true;
                        {
                            let s = arc.lock().unwrap();
                            if let Some(job) = &s.job {
                                job.terminate();
                            }
                        }
                        let _ = child.kill();
                        let _ = child.wait();
                        exit_code = -1;
                        break;
                    }
                    std::thread::sleep(std::time::Duration::from_millis(50));
                }
                Err(_) => {
                    exit_code = -1;
                    break;
                }
            }
        }

        let stdout = out_handle.join().unwrap_or_default();
        let stderr = err_handle.join().unwrap_or_default();

        let mut killed_by_cap = false;
        if !timed_out && exit_code != 0 {
            let s = arc.lock().unwrap();
            if let Some(job) = &s.job {
                killed_by_cap = job.peak_job_memory() >= (ram_cap as f64 * 0.95) as i64;
            }
        }

        Ok(ExecResult {
            exit_code,
            stdout,
            stderr,
            duration_s: started.elapsed().as_secs_f64(),
            timed_out,
            killed_by_cap,
            ok: exit_code == 0 && !timed_out && !killed_by_cap,
        })
    }

    pub fn usage(&self, id: &str) -> Result<ResourceUsage> {
        let arc = self.live_of(id)?;
        let mut s = arc.lock().unwrap();
        let mut active = 0;
        let mut peak = s.peak_ram;
        if let Some(job) = &s.job {
            active = job.active_processes();
            let p = job.peak_job_memory();
            if p > peak {
                peak = p;
            }
        }
        s.peak_ram = peak;
        Ok(ResourceUsage {
            cpu_percent: 0.0,
            ram_bytes: peak,
            peak_ram_bytes: peak,
            active_processes: active,
            wall_clock_s: s.created_at.elapsed().as_secs_f64(),
        })
    }

    // --- files (all via resolve_in_jail) ---
    pub fn write_file(&self, id: &str, rel: &str, content: &str) -> Result<FileEntry> {
        let arc = self.live_of(id)?;
        let workdir = arc.lock().unwrap().workdir.clone();
        let target = resolve_in_jail(&workdir, rel)?;
        if let Some(parent) = target.parent() {
            std::fs::create_dir_all(long_path_for_new(parent))
                .map_err(|e| WorkError::operation(format!("mkdir: {e}")))?;
        }
        let mut f = std::fs::File::create(long_path_for_new(&target))
            .map_err(|e| WorkError::operation(format!("create: {e}")))?;
        f.write_all(content.as_bytes())
            .map_err(|e| WorkError::operation(format!("write: {e}")))?;
        entry_for(&workdir, &target)
    }

    pub fn read_file(&self, id: &str, rel: &str) -> Result<String> {
        let arc = self.live_of(id)?;
        let workdir = arc.lock().unwrap().workdir.clone();
        let target = resolve_in_jail(&workdir, rel)?;
        std::fs::read_to_string(long_path_for_new(&target))
            .map_err(|_| WorkError::not_found(format!("File not found: {rel}")))
    }

    pub fn list_dir(&self, id: &str, rel: &str) -> Result<Vec<FileEntry>> {
        let arc = self.live_of(id)?;
        let workdir = arc.lock().unwrap().workdir.clone();
        let rel = if rel.is_empty() { "." } else { rel };
        let target = resolve_in_jail(&workdir, rel)?;
        let lp = long_path_for_new(&target);
        let meta = std::fs::metadata(&lp).map_err(|_| WorkError::not_found(format!("Path not found: {rel}")))?;
        if !meta.is_dir() {
            return Ok(vec![entry_for(&workdir, &target)?]);
        }
        let mut names: Vec<_> = std::fs::read_dir(&lp)
            .map_err(|e| WorkError::operation(format!("readdir: {e}")))?
            .filter_map(|e| e.ok().map(|e| e.file_name()))
            .collect();
        names.sort();
        let mut out = Vec::new();
        for n in names {
            let child = target.join(&n);
            if let Ok(e) = entry_for(&workdir, &child) {
                out.push(e);
            }
        }
        Ok(out)
    }

    pub fn remove(&self, id: &str, rel: &str) -> Result<()> {
        let arc = self.live_of(id)?;
        let workdir = arc.lock().unwrap().workdir.clone();
        let target = resolve_in_jail(&workdir, rel)?;
        let lp = long_path_for_new(&target);
        if lp.is_dir() {
            let _ = std::fs::remove_dir_all(&lp);
        } else {
            let _ = std::fs::remove_file(&lp);
        }
        Ok(())
    }

    pub fn raw_path(&self, id: &str, rel: &str) -> Result<PathBuf> {
        let arc = self.live_of(id)?;
        let workdir = arc.lock().unwrap().workdir.clone();
        let target = resolve_in_jail(&workdir, rel)?;
        if !long_path_for_new(&target).exists() {
            return Err(WorkError::not_found(format!("File not found: {rel}")));
        }
        Ok(target)
    }

    // --- snapshot / restore ---
    pub fn snapshot(&self, id: &str) -> Result<String> {
        let info = self.get(id)?;
        let reff = rand_id("snap_");
        std::fs::create_dir_all(&self.snapshots_root)
            .map_err(|e| WorkError::operation(format!("mkdir snapshots: {e}")))?;
        let dest = self.snapshots_root.join(format!("{reff}.zip"));
        crate::snapshot::snapshot_workdir(&info.workdir, &dest)?;
        let sidecar = serde_json::json!({
            "ref": reff, "source_sandbox": id, "backend": info.backend, "quota": info.quota,
        });
        let _ = std::fs::write(
            self.snapshots_root.join(format!("{reff}.json")),
            serde_json::to_string_pretty(&sidecar).unwrap_or_default(),
        );
        Ok(reff)
    }

    pub fn restore(&self, reff: &str) -> Result<SandboxInfo> {
        let src = self.snapshots_root.join(format!("{reff}.zip"));
        if !src.exists() {
            return Err(WorkError::not_found(format!("Snapshot not found: {reff}")));
        }
        let mut quota = None;
        let sidecar = self.snapshots_root.join(format!("{reff}.json"));
        if let Ok(text) = std::fs::read_to_string(&sidecar) {
            if let Ok(meta) = serde_json::from_str::<serde_json::Value>(&text) {
                if let Some(q) = meta.get("quota") {
                    quota = serde_json::from_value::<SandboxQuota>(q.clone()).ok();
                }
            }
        }
        let info = self.create("process", quota)?;
        crate::snapshot::restore_into(&info.workdir, &src)?;
        Ok(info)
    }

    pub fn list_snapshots(&self) -> Vec<serde_json::Value> {
        let mut out = Vec::new();
        let Ok(entries) = std::fs::read_dir(&self.snapshots_root) else {
            return out;
        };
        let mut zips: Vec<_> = entries
            .filter_map(|e| e.ok())
            .filter(|e| e.path().extension().map(|x| x == "zip").unwrap_or(false))
            .collect();
        zips.sort_by_key(|e| e.file_name());
        for e in zips {
            let reff = e.path().file_stem().unwrap().to_string_lossy().to_string();
            let mut obj = serde_json::Map::new();
            obj.insert("ref".into(), serde_json::json!(reff));
            if let Ok(meta) = e.metadata() {
                obj.insert("size_bytes".into(), serde_json::json!(meta.len()));
            }
            let sidecar = self.snapshots_root.join(format!("{reff}.json"));
            if let Ok(text) = std::fs::read_to_string(&sidecar) {
                if let Ok(serde_json::Value::Object(m)) = serde_json::from_str(&text) {
                    for (k, v) in m {
                        obj.insert(k, v);
                    }
                }
            }
            out.push(serde_json::Value::Object(obj));
        }
        out
    }
}

fn entry_for(workdir: &str, abs: &std::path::Path) -> Result<FileEntry> {
    let lp = long_path_for_new(abs);
    let meta = std::fs::metadata(&lp).map_err(|e| WorkError::operation(format!("stat: {e}")))?;
    // Normalize both sides (strip any \\?\ prefix) before computing the
    // relative archive-style path, so resolve_in_jail's canonical form lines up
    // with the plain workdir string.
    let strip = |s: &str| -> String {
        s.strip_prefix(r"\\?\UNC\")
            .map(|x| format!(r"\\{x}"))
            .or_else(|| s.strip_prefix(r"\\?\").map(|x| x.to_string()))
            .unwrap_or_else(|| s.to_string())
    };
    let abs_norm = strip(&abs.to_string_lossy());
    let work_norm = strip(workdir);
    let rel = abs_norm
        .strip_prefix(&work_norm)
        .unwrap_or(&abs_norm)
        .trim_start_matches(['\\', '/'])
        .replace('\\', "/");
    let modified = meta
        .modified()
        .ok()
        .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0);
    Ok(FileEntry {
        path: rel,
        is_dir: meta.is_dir(),
        size: if meta.is_dir() { 0 } else { meta.len() as i64 },
        modified,
    })
}
