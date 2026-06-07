// Filesystem jail: resolve a client path strictly inside the sandbox workdir.
// Mirrors the Python resolve_in_jail.
use crate::types::{Result, WorkError};
use std::path::{Component, Path, PathBuf};

pub fn resolve_in_jail(workdir: &str, rel_path: &str) -> Result<PathBuf> {
    if rel_path.is_empty() {
        return Err(WorkError::path_escape("Path is required."));
    }
    let raw = Path::new(rel_path);
    // Reject absolute paths and drive/UNC roots.
    if raw.is_absolute() {
        return Err(WorkError::path_escape(format!("Absolute paths are not allowed: {rel_path}")));
    }
    let candidate = rel_path.replace('\\', "/");
    let candidate = candidate.trim_start_matches('/');
    let first = candidate.split('/').next().unwrap_or("");
    if first.contains(':') {
        return Err(WorkError::path_escape(format!("Drive-absolute paths are not allowed: {rel_path}")));
    }

    let root = std::fs::canonicalize(workdir).unwrap_or_else(|_| PathBuf::from(workdir));
    let mut target = root.clone();
    for comp in Path::new(candidate).components() {
        match comp {
            Component::Normal(p) => target.push(p),
            Component::CurDir => {}
            Component::ParentDir => {
                return Err(WorkError::path_escape(format!("Path escapes the sandbox: {rel_path}")));
            }
            _ => return Err(WorkError::path_escape(format!("Invalid path: {rel_path}"))),
        }
    }

    // Containment: lexical check already done via component scan; also verify
    // the canonical form (where it exists) stays under root for symlink safety.
    if let Ok(real) = std::fs::canonicalize(&target) {
        if !real.starts_with(&root) {
            return Err(WorkError::path_escape(format!("Path escapes the sandbox via a link: {rel_path}")));
        }
    }
    Ok(target)
}

/// Windows extended-length path so deep node_modules beat MAX_PATH.
pub fn long_path(p: &Path) -> PathBuf {
    let abs = std::fs::canonicalize(p).unwrap_or_else(|_| p.to_path_buf());
    let s = abs.to_string_lossy().to_string();
    if s.starts_with(r"\\?\") {
        return PathBuf::from(s);
    }
    if let Some(stripped) = s.strip_prefix(r"\\") {
        return PathBuf::from(format!(r"\\?\UNC\{stripped}"));
    }
    PathBuf::from(format!(r"\\?\{s}"))
}

/// Build a \\?\ path for a target that may not exist yet (for create/write).
pub fn long_path_for_new(p: &Path) -> PathBuf {
    let s = p.to_string_lossy().to_string();
    if s.starts_with(r"\\?\") {
        return PathBuf::from(s);
    }
    // Resolve to absolute lexically without requiring existence.
    let abs = if p.is_absolute() {
        p.to_path_buf()
    } else {
        std::env::current_dir().unwrap_or_default().join(p)
    };
    let s = abs.to_string_lossy().to_string();
    if let Some(stripped) = s.strip_prefix(r"\\") {
        return PathBuf::from(format!(r"\\?\UNC\{stripped}"));
    }
    PathBuf::from(format!(r"\\?\{s}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn allows_relative() {
        let dir = std::env::temp_dir().join(format!("jail_{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let p = resolve_in_jail(dir.to_str().unwrap(), "src/a.txt").unwrap();
        assert!(p.ends_with("a.txt"));
    }

    #[test]
    fn rejects_parent_escape() {
        let dir = std::env::temp_dir();
        assert!(resolve_in_jail(dir.to_str().unwrap(), "../../etc/passwd").is_err());
    }

    #[test]
    fn rejects_absolute() {
        let dir = std::env::temp_dir();
        assert!(resolve_in_jail(dir.to_str().unwrap(), r"C:\Windows\win.ini").is_err());
    }
}
