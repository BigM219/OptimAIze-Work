// Snapshot/restore the workdir as a zip, using Windows extended-length paths so
// deep node_modules survive MAX_PATH. Mirrors the Python implementation,
// including the zip-slip guard on restore.

use crate::jail::{long_path, long_path_for_new};
use crate::types::{Result, WorkError};
use std::io::{Read, Write};
use std::path::Path;
use walkdir::WalkDir;
use zip::write::SimpleFileOptions;

pub fn snapshot_workdir(workdir: &str, dest_zip: &Path) -> Result<()> {
    let root = std::path::Path::new(workdir);
    if let Some(parent) = dest_zip.parent() {
        std::fs::create_dir_all(parent)
            .map_err(|e| WorkError::operation(format!("mkdir snapshots: {e}")))?;
    }
    let file = std::fs::File::create(dest_zip)
        .map_err(|e| WorkError::operation(format!("create zip: {e}")))?;
    let mut zip = zip::ZipWriter::new(file);
    let options = SimpleFileOptions::default()
        .compression_method(zip::CompressionMethod::Deflated)
        .compression_level(Some(1));

    let walk_root = long_path(root);
    let walk_root_str = walk_root.to_string_lossy().to_string();
    for entry in WalkDir::new(&walk_root).into_iter().filter_map(|e| e.ok()) {
        if !entry.file_type().is_file() {
            continue;
        }
        let abs = entry.path();
        // Strip the \\?\ (and root) prefix to compute a portable archive name.
        let abs_str = abs.to_string_lossy().to_string();
        let rel = abs_str
            .strip_prefix(&walk_root_str)
            .unwrap_or(&abs_str)
            .trim_start_matches(['\\', '/'])
            .replace('\\', "/");
        if rel.is_empty() {
            continue;
        }
        // Transient/locked files: skip like the Python path.
        let mut f = match std::fs::File::open(abs) {
            Ok(f) => f,
            Err(_) => continue,
        };
        let mut buf = Vec::new();
        if f.read_to_end(&mut buf).is_err() {
            continue;
        }
        if zip.start_file(&rel, options).is_err() {
            continue;
        }
        let _ = zip.write_all(&buf);
    }
    zip.finish().map_err(|e| WorkError::operation(format!("finish zip: {e}")))?;
    Ok(())
}

pub fn restore_into(workdir: &str, src_zip: &Path) -> Result<()> {
    let root = std::path::Path::new(workdir);
    let file = std::fs::File::open(src_zip)
        .map_err(|_| WorkError::not_found(format!("Snapshot archive not found: {}", src_zip.display())))?;
    let mut archive =
        zip::ZipArchive::new(file).map_err(|e| WorkError::operation(format!("open zip: {e}")))?;

    for i in 0..archive.len() {
        let mut entry = archive
            .by_index(i)
            .map_err(|e| WorkError::operation(format!("zip entry: {e}")))?;
        if entry.is_dir() {
            continue;
        }
        let name = entry.name().replace('/', "\\");
        let target = root.join(&name);
        // zip-slip guard: target must stay under root (lexically).
        if !target.starts_with(root) {
            return Err(WorkError::operation(format!("Unsafe path in snapshot: {}", entry.name())));
        }
        if let Some(parent) = target.parent() {
            std::fs::create_dir_all(long_path_for_new(parent))
                .map_err(|e| WorkError::operation(format!("mkdir restore: {e}")))?;
        }
        let mut out = std::fs::File::create(long_path_for_new(&target))
            .map_err(|e| WorkError::operation(format!("create file: {e}")))?;
        std::io::copy(&mut entry, &mut out)
            .map_err(|e| WorkError::operation(format!("copy: {e}")))?;
    }
    Ok(())
}
