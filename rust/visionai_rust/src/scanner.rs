//! Subfase 6.1 + P1: escaneo paralelo de medios (`jwalk`), lectura de
//! cabeceras EXIF/dimensiones sin decodificar píxeles (`imagesize` + `kamadak-exif`),
//! huellas parciales/completas SHA-256 paralelas (`rayon` + `sha2`).
//! Cero panic!/unwrap() sobre archivos del usuario; 100 % local y solo lectura.

use std::collections::HashSet;
use std::fs::{self, File};
use std::io::{BufReader, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use exif::{In, Reader, Tag};
use rayon::prelude::*;
use sha2::{Digest, Sha256};

const VIDEO_EXTS: &[&str] = &[".mp4", ".avi", ".mov", ".mkv", ".webm"];
const EXIF_EXTS: &[&str] = &[".jpg", ".jpeg", ".tif", ".tiff", ".webp"];
const SAMPLE_BYTES: usize = 64 * 1024;
const SHA_BUF_SIZE: usize = 512 * 1024;

fn norm_exts(exts: &[String]) -> HashSet<String> {
    exts.iter()
        .map(|e| {
            let low = e.to_ascii_lowercase();
            if low.starts_with('.') {
                low
            } else {
                format!(".{}", low)
            }
        })
        .collect()
}

fn norm_folder_key(p: &str) -> String {
    let mut s = p.replace('/', "\\");
    while s.len() > 3 && s.ends_with('\\') {
        s.pop();
    }
    if cfg!(windows) {
        s.to_ascii_lowercase()
    } else {
        s
    }
}

fn is_under_excluded(path_str: &str, excluded: &[String]) -> bool {
    if excluded.is_empty() {
        return false;
    }
    let norm = norm_folder_key(path_str);
    for ex in excluded {
        if norm == *ex {
            return true;
        }
        if norm.starts_with(ex.as_str()) {
            let rest = &norm[ex.len()..];
            if rest.starts_with('\\') || rest.starts_with('/') {
                return true;
            }
        }
    }
    false
}

fn mtime_secs_f64(t: SystemTime) -> f64 {
    match t.duration_since(UNIX_EPOCH) {
        Ok(d) => d.as_secs_f64(),
        Err(e) => -(e.duration().as_secs_f64()),
    }
}

fn mtime_ns_i64(t: SystemTime) -> Option<i64> {
    let ns: i128 = match t.duration_since(UNIX_EPOCH) {
        Ok(d) => (d.as_secs() as i128) * 1_000_000_000 + (d.subsec_nanos() as i128),
        Err(e) => {
            let d = e.duration();
            -((d.as_secs() as i128) * 1_000_000_000 + (d.subsec_nanos() as i128))
        }
    };
    i64::try_from(ns).ok()
}

fn read_exif_orientation_fast(path: &Path) -> u32 {
    let file = match File::open(path) {
        Ok(f) => f,
        Err(_) => return 1,
    };
    let mut reader = BufReader::with_capacity(8192, file);
    let exif = match Reader::new().read_from_container(&mut reader) {
        Ok(e) => e,
        Err(_) => return 1,
    };
    exif.get_field(Tag::Orientation, In::PRIMARY)
        .and_then(|f| f.value.get_uint(0))
        .unwrap_or(1)
}

/// Lee (ancho, alto) solo desde la cabecera del archivo (sin decodificar píxeles)
/// aplicando el giro de orientación EXIF (tags 5, 6, 7, 8).
pub fn probe_image_dims_one(path: &Path) -> (Option<u32>, Option<u32>) {
    let ext = match path.extension().and_then(|s| s.to_str()) {
        Some(e) => format!(".{}", e.to_ascii_lowercase()),
        None => return (None, None),
    };
    if VIDEO_EXTS.contains(&ext.as_str()) {
        return (None, None);
    }
    let dims = match imagesize::size(path) {
        Ok(d) if d.width > 0 && d.height > 0 => d,
        _ => return (None, None),
    };
    let mut w = dims.width as u32;
    let mut h = dims.height as u32;
    if EXIF_EXTS.contains(&ext.as_str()) {
        let orient = read_exif_orientation_fast(path);
        if matches!(orient, 5 | 6 | 7 | 8) {
            std::mem::swap(&mut w, &mut h);
        }
    }
    (Some(w), Some(h))
}

pub fn probe_image_dims_batch_impl(paths: &[String]) -> Vec<(Option<u32>, Option<u32>)> {
    paths
        .par_iter()
        .map(|p| probe_image_dims_one(Path::new(p)))
        .collect()
}

/// Escaneo nativo con `fs::read_dir` (en Windows `DirEntry::metadata()` lee
/// `WIN32_FIND_DATA` sin syscall extra por archivo) en orden determinista.
pub fn scan_media_fast_impl(
    root: &str,
    exts: &[String],
) -> Vec<(String, u64, f64, bool)> {
    let allowed = norm_exts(exts);
    let mut out: Vec<(String, u64, f64, bool)> = Vec::new();
    let mut stack: Vec<PathBuf> = vec![PathBuf::from(root)];
    while let Some(dir) = stack.pop() {
        let rd = match fs::read_dir(&dir) {
            Ok(r) => r,
            Err(_) => continue,
        };
        for ent in rd.flatten() {
            let ft = match ent.file_type() {
                Ok(t) => t,
                Err(_) => continue,
            };
            if ft.is_symlink() {
                continue;
            }
            if ft.is_dir() {
                stack.push(ent.path());
                continue;
            }
            if !ft.is_file() {
                continue;
            }
            let path = ent.path();
            let ext = match path.extension().and_then(|s| s.to_str()) {
                Some(e) => format!(".{}", e.to_ascii_lowercase()),
                None => continue,
            };
            if !allowed.is_empty() && !allowed.contains(&ext) {
                continue;
            }
            let meta = match ent.metadata() {
                Ok(m) => m,
                Err(_) => continue,
            };
            let size = meta.len();
            let mtime = meta.modified().ok().map(mtime_secs_f64).unwrap_or(0.0);
            let is_video = VIDEO_EXTS.contains(&ext.as_str());
            if let Some(s) = path.to_str() {
                out.push((s.to_string(), size, mtime, is_video));
            }
        }
    }
    out.sort_unstable_by(|a, b| a.0.cmp(&b.0));
    out
}

/// Escaneo nativo con poda de carpetas excluidas e ignoradas, más lectura
/// opcional de dimensiones de cabecera (EXIF-aware) en paralelo con `rayon`.
pub fn scan_media_filtered_impl(
    root: &str,
    exts: &[String],
    excluded_dirs: &[String],
    ignore_names: &[String],
    probe_dims: bool,
) -> Vec<(String, u64, f64, bool, Option<u32>, Option<u32>)> {
    let allowed = norm_exts(exts);
    let excl: Vec<String> = excluded_dirs
        .iter()
        .filter(|s| !s.trim().is_empty())
        .map(|s| norm_folder_key(s))
        .collect();
    let ign: HashSet<String> = ignore_names
        .iter()
        .map(|s| s.to_ascii_lowercase())
        .collect();

    if is_under_excluded(root, &excl) {
        return Vec::new();
    }

    let mut raw: Vec<(String, u64, f64, bool)> = Vec::new();
    let mut stack: Vec<PathBuf> = vec![PathBuf::from(root)];
    while let Some(dir) = stack.pop() {
        let rd = match fs::read_dir(&dir) {
            Ok(r) => r,
            Err(_) => continue,
        };
        for ent in rd.flatten() {
            let name_low = ent.file_name().to_string_lossy().to_ascii_lowercase();
            if ign.contains(&name_low) || name_low.starts_with(".ckpt_") {
                continue;
            }
            let ft = match ent.file_type() {
                Ok(t) => t,
                Err(_) => continue,
            };
            if ft.is_symlink() {
                continue;
            }
            let path = ent.path();
            if ft.is_dir() {
                if let Some(ps) = path.to_str() {
                    if !is_under_excluded(ps, &excl) {
                        stack.push(path);
                    }
                }
                continue;
            }
            if !ft.is_file() {
                continue;
            }
            let ext = match path.extension().and_then(|s| s.to_str()) {
                Some(e) => format!(".{}", e.to_ascii_lowercase()),
                None => continue,
            };
            if !allowed.is_empty() && !allowed.contains(&ext) {
                continue;
            }
            let path_str = match path.to_str() {
                Some(s) => s,
                None => continue,
            };
            if is_under_excluded(path_str, &excl) {
                continue;
            }
            let meta = match ent.metadata() {
                Ok(m) => m,
                Err(_) => continue,
            };
            let size = meta.len();
            let mtime = meta.modified().ok().map(mtime_secs_f64).unwrap_or(0.0);
            let is_video = VIDEO_EXTS.contains(&ext.as_str());
            raw.push((path_str.to_string(), size, mtime, is_video));
        }
    }

    let mut out: Vec<(String, u64, f64, bool, Option<u32>, Option<u32>)> = if probe_dims {
        raw.into_par_iter()
            .map(|(p, sz, mt, is_v)| {
                let (w, h) = if is_v {
                    (None, None)
                } else {
                    probe_image_dims_one(Path::new(&p))
                };
                (p, sz, mt, is_v, w, h)
            })
            .collect()
    } else {
        raw.into_iter()
            .map(|(p, sz, mt, is_v)| (p, sz, mt, is_v, None, None))
            .collect()
    };

    out.sort_unstable_by(|a, b| a.0.cmp(&b.0));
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

fn read_exact_up_to(file: &mut File, buf: &mut [u8]) -> std::io::Result<usize> {
    let mut total = 0usize;
    while total < buf.len() {
        let n = file.read(&mut buf[total..])?;
        if n == 0 {
            break;
        }
        total += n;
    }
    Ok(total)
}

fn fingerprint_one(
    path: &Path,
    expected_size: u64,
    expected_mtime_ns: i64,
    partial: bool,
) -> (Option<String>, u64) {
    let mut read_bytes: u64 = 0;
    let mut file = match File::open(path) {
        Ok(f) => f,
        Err(_) => return (None, 0),
    };
    let meta_open = match file.metadata() {
        Ok(m) if m.is_file() => m,
        _ => return (None, 0),
    };
    let mt_open = match meta_open.modified().ok().and_then(mtime_ns_i64) {
        Some(v) => v,
        None => return (None, 0),
    };
    if meta_open.len() != expected_size || mt_open != expected_mtime_ns {
        return (None, 0);
    }

    let mut hasher = Sha256::new();
    if partial {
        let mut buf = vec![0u8; SAMPLE_BYTES];
        let n1 = match read_exact_up_to(&mut file, &mut buf) {
            Ok(n) => n,
            Err(_) => return (None, read_bytes),
        };
        hasher.update(&buf[..n1]);
        read_bytes += n1 as u64;
        if expected_size > SAMPLE_BYTES as u64 {
            let pos = (SAMPLE_BYTES as u64).max(expected_size - SAMPLE_BYTES as u64);
            if file.seek(SeekFrom::Start(pos)).is_err() {
                return (None, read_bytes);
            }
            let n2 = match read_exact_up_to(&mut file, &mut buf) {
                Ok(n) => n,
                Err(_) => return (None, read_bytes),
            };
            hasher.update(&buf[..n2]);
            read_bytes += n2 as u64;
        }
    } else {
        let mut buf = vec![0u8; SHA_BUF_SIZE];
        loop {
            let n = match file.read(&mut buf) {
                Ok(0) => break,
                Ok(n) => n,
                Err(_) => return (None, read_bytes),
            };
            hasher.update(&buf[..n]);
            read_bytes += n as u64;
        }
        if read_bytes != expected_size {
            return (None, read_bytes);
        }
    }

    // Revalidar tras leer que el archivo no cambió durante el hash
    let meta_end = match file.metadata() {
        Ok(m) if m.is_file() => m,
        _ => return (None, read_bytes),
    };
    let mt_end = match meta_end.modified().ok().and_then(mtime_ns_i64) {
        Some(v) => v,
        None => return (None, read_bytes),
    };
    if meta_end.len() != expected_size || mt_end != expected_mtime_ns {
        return (None, read_bytes);
    }
    let meta_path = match std::fs::metadata(path) {
        Ok(m) if m.is_file() => m,
        _ => return (None, read_bytes),
    };
    let mt_path = match meta_path.modified().ok().and_then(mtime_ns_i64) {
        Some(v) => v,
        None => return (None, read_bytes),
    };
    if meta_path.len() != expected_size || mt_path != expected_mtime_ns {
        return (None, read_bytes);
    }

    (Some(hex::encode(hasher.finalize())), read_bytes)
}

/// Huella parcial (64 KB cabecera + 64 KB cola) o completa (SHA-256) en paralelo.
pub fn fingerprint_batch_impl(
    jobs: &[(String, u64, i64)],
    partial: bool,
) -> Vec<(Option<String>, u64)> {
    jobs.par_iter()
        .map(|(p, sz, mt_ns)| fingerprint_one(Path::new(p), *sz, *mt_ns, partial))
        .collect()
}
