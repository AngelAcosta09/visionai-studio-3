//! Subfase 6.1: escaneo rápido de medios y SHA-256 paralelo con rayon.
//! Cero panic!/unwrap() sobre archivos del usuario; 100 % local.

use std::collections::HashSet;
use std::fs::File;
use std::io::Read;
use std::path::Path;
use std::time::UNIX_EPOCH;

use rayon::prelude::*;
use sha2::{Digest, Sha256};
use walkdir::WalkDir;

const VIDEO_EXTS: &[&str] = &[".mp4", ".avi", ".mov", ".mkv", ".webm"];
const SHA_BUF_SIZE: usize = 128 * 1024;

pub fn scan_media_fast_impl(
    root: &str,
    exts: &[String],
) -> Vec<(String, u64, f64, bool)> {
    let allowed: HashSet<String> = exts
        .iter()
        .map(|e| {
            let low = e.to_ascii_lowercase();
            if low.starts_with('.') {
                low
            } else {
                format!(".{}", low)
            }
        })
        .collect();

    let mut out: Vec<(String, u64, f64, bool)> = Vec::new();
    for entry in WalkDir::new(root).follow_links(false).into_iter().flatten() {
        if !entry.file_type().is_file() {
            continue;
        }
        let path = entry.path();
        let ext = match path.extension().and_then(|s| s.to_str()) {
            Some(e) => format!(".{}", e.to_ascii_lowercase()),
            None => continue,
        };
        if !allowed.is_empty() && !allowed.contains(&ext) {
            continue;
        }
        let meta = match entry.metadata() {
            Ok(m) => m,
            Err(_) => continue,
        };
        let size = meta.len();
        let mtime = meta
            .modified()
            .ok()
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map(|d| d.as_secs_f64())
            .unwrap_or(0.0);
        let is_video = VIDEO_EXTS.contains(&ext.as_str());
        if let Some(s) = path.to_str() {
            out.push((s.to_string(), size, mtime, is_video));
        }
    }
    out.sort_by(|a, b| a.0.cmp(&b.0));
    out
}

fn sha256_one(path: &Path) -> Option<String> {
    let mut file = File::open(path).ok()?;
    let mut hasher = Sha256::new();
    let mut buf = vec![0u8; SHA_BUF_SIZE];
    loop {
        let n = file.read(&mut buf).ok()?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Some(hex::encode(hasher.finalize()))
}

pub fn sha256_batch_impl(paths: &[String]) -> Vec<Option<String>> {
    paths
        .par_iter()
        .map(|p| sha256_one(Path::new(p)))
        .collect()
}
