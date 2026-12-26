//! Gestor de archivos multimedia y comparador paralelo de duplicados en Rust.
//! - Solo expone directorios navegables y archivos de imagen o vídeo.
//! - Nunca modifica ni borra archivos originales (100 % solo lectura).
//! - Libera el GIL de Python y paraleliza con Rayon (pre-filtro por tamaño ->
//!   huella parcial 64 KB -> SHA-256 completo).

use std::collections::{HashMap, HashSet};
use std::fs::{self, File};
use std::io::{BufReader, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use rayon::prelude::*;
use sha2::{Digest, Sha256};

const IMAGE_EXTS: &[&str] = &[
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff",
    ".heic", ".heif", ".avif", ".jfif", ".jpe", ".dng", ".cr2", ".nef", ".arw",
];

const VIDEO_EXTS: &[&str] = &[
    ".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".wmv", ".flv",
    ".3gp", ".3g2", ".ts", ".mts", ".m2ts", ".mpg", ".mpeg", ".ogv",
];

const SKIP_DIRS: &[&str] = &[
    "$recycle.bin",
    "system volume information",
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "windows",
];

const SAMPLE_BYTES: usize = 64 * 1024;
const SHA_BUF: usize = 512 * 1024;

#[inline]
fn ext_lower(path: &Path) -> String {
    match path.extension().and_then(|e| e.to_str()) {
        Some(ext) => format!(".{}", ext.to_ascii_lowercase()),
        None => String::new(),
    }
}

#[inline]
fn classify_media(ext: &str) -> Option<bool> {
    if VIDEO_EXTS.contains(&ext) {
        Some(true)
    } else if IMAGE_EXTS.contains(&ext) {
        Some(false)
    } else {
        None
    }
}

#[inline]
fn mtime_f64(t: SystemTime) -> f64 {
    t.duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs_f64())
        .unwrap_or(0.0)
}

fn norm_key(p: &str) -> String {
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

fn is_under(path_norm: &str, root_norm: &str) -> bool {
    if path_norm == root_norm {
        return true;
    }
    if path_norm.starts_with(root_norm) {
        let rest = &path_norm[root_norm.len()..];
        return rest.starts_with('\\') || rest.starts_with('/') || root_norm.ends_with('\\');
    }
    false
}

fn should_skip_dir_name(name: &str) -> bool {
    let low = name.to_ascii_lowercase();
    low.starts_with(".ckpt_") || SKIP_DIRS.contains(&low.as_str())
}

/// Lista las unidades de disco disponibles (p. ej. `C:\`, `F:\`).
pub fn fm_list_drives_impl() -> Vec<(String, String)> {
    let mut out = Vec::new();
    if cfg!(windows) {
        for letter in b'A'..=b'Z' {
            let root = format!("{}:\\", letter as char);
            if Path::new(&root).exists() {
                let label = format!("Disco ({}:)", letter as char);
                out.push((label, root));
            }
        }
    } else {
        out.push(("Raíz (/)".to_string(), "/".to_string()));
    }
    out
}

/// Cuenta en un solo nivel cuántas fotos, vídeos y bytes contiene una subcarpeta.
fn quick_dir_media_counts(dir: &Path) -> (u64, u64, u64) {
    let rd = match fs::read_dir(dir) {
        Ok(r) => r,
        Err(_) => return (0, 0, 0),
    };
    let mut fotos: u64 = 0;
    let mut videos: u64 = 0;
    let mut bytes: u64 = 0;
    let mut vistos: usize = 0;
    for entry in rd.flatten() {
        vistos += 1;
        if vistos > 8000 {
            break;
        }
        let path = entry.path();
        let ft = match entry.file_type() {
            Ok(t) => t,
            Err(_) => continue,
        };
        if !ft.is_file() {
            continue;
        }
        let ext = ext_lower(&path);
        if let Some(is_vid) = classify_media(&ext) {
            if is_vid {
                videos += 1;
            } else {
                fotos += 1;
            }
            if let Ok(md) = entry.metadata() {
                bytes = bytes.saturating_add(md.len());
            }
        }
    }
    (fotos, videos, bytes)
}

/// Lista un directorio mostrando SOLO subcarpetas navegables y archivos de imagen/vídeo.
/// Si se pasa `excluded_dirs`, omite subcarpetas excluidas/papelera ANTES de contar sus archivos.
/// Devuelve `(dirs, files, parent_path)`.
pub fn fm_list_dir_impl(
    path_str: &str,
    sort_by: &str,
    desc: bool,
    filter_kind: &str,
    query: &str,
    excluded_dirs: Option<&[String]>,
) -> (
    Vec<(String, String, u64, u64, u64, f64)>,
    Vec<(String, String, bool, u64, f64, String)>,
    Option<String>,
) {
    let root = Path::new(path_str);
    let parent = root
        .parent()
        .filter(|p| !p.as_os_str().is_empty())
        .map(|p| p.to_string_lossy().into_owned());

    let rd = match fs::read_dir(root) {
        Ok(r) => r,
        Err(_) => return (Vec::new(), Vec::new(), parent),
    };

    let excl_norms: Vec<String> = excluded_dirs
        .unwrap_or(&[])
        .iter()
        .filter(|s| !s.trim().is_empty())
        .map(|s| norm_key(s.trim()))
        .collect();

    let q = query.trim().to_ascii_lowercase();
    let mut raw_dirs: Vec<(String, PathBuf, f64)> = Vec::new();
    let mut files: Vec<(String, String, bool, u64, f64, String)> = Vec::new();

    for entry in rd.flatten() {
        let ft = match entry.file_type() {
            Ok(t) => t,
            Err(_) => continue,
        };
        let path = entry.path();
        let name = entry.file_name().to_string_lossy().into_owned();
        if name.is_empty() {
            continue;
        }
        if ft.is_dir() {
            if should_skip_dir_name(&name) {
                continue;
            }
            if !excl_norms.is_empty() {
                let pn = norm_key(&path.to_string_lossy());
                if excl_norms.iter().any(|ex| is_under(&pn, ex)) {
                    continue;
                }
            }
            if !q.is_empty() && !name.to_ascii_lowercase().contains(&q) {
                continue;
            }
            let mt = entry
                .metadata()
                .ok()
                .and_then(|m| m.modified().ok())
                .map(mtime_f64)
                .unwrap_or(0.0);
            raw_dirs.push((name, path, mt));
        } else if ft.is_file() {
            let ext = ext_lower(&path);
            let is_vid = match classify_media(&ext) {
                Some(v) => v,
                None => continue, // Ocultar estrictamente todo archivo que no sea imagen o vídeo
            };
            if filter_kind == "image" && is_vid {
                continue;
            }
            if filter_kind == "video" && !is_vid {
                continue;
            }
            if !q.is_empty() && !name.to_ascii_lowercase().contains(&q) {
                continue;
            }
            let md = match entry.metadata() {
                Ok(m) => m,
                Err(_) => continue,
            };
            let size = md.len();
            let mt = md.modified().map(mtime_f64).unwrap_or(0.0);
            files.push((
                name,
                path.to_string_lossy().into_owned(),
                is_vid,
                size,
                mt,
                ext,
            ));
        }
    }

    // Contar en paralelo los medios directos de cada subcarpeta
    let mut dirs: Vec<(String, String, u64, u64, u64, f64)> = raw_dirs
        .into_par_iter()
        .map(|(name, p, mt)| {
            let (fotos, videos, bytes) = quick_dir_media_counts(&p);
            (name, p.to_string_lossy().into_owned(), fotos, videos, bytes, mt)
        })
        .collect();

    // Ordenar carpetas
    dirs.sort_by(|a, b| {
        let ord = match sort_by {
            "mtime" => a.5.partial_cmp(&b.5).unwrap_or(std::cmp::Ordering::Equal),
            "size" => a.4.cmp(&b.4),
            "count" => (a.2 + a.3).cmp(&(b.2 + b.3)),
            _ => a.0.to_ascii_lowercase().cmp(&b.0.to_ascii_lowercase()),
        };
        if desc { ord.reverse() } else { ord }
    });

    // Ordenar archivos multimedia
    files.sort_by(|a, b| {
        let ord = match sort_by {
            "mtime" => a.4.partial_cmp(&b.4).unwrap_or(std::cmp::Ordering::Equal),
            "size" => a.3.cmp(&b.3),
            "ext" => a.5.cmp(&b.5).then_with(|| a.0.to_ascii_lowercase().cmp(&b.0.to_ascii_lowercase())),
            _ => a.0.to_ascii_lowercase().cmp(&b.0.to_ascii_lowercase()),
        };
        if desc { ord.reverse() } else { ord }
    });

    (dirs, files, parent)
}

#[derive(Clone)]
struct MediaEntry {
    path: String,
    parent: String,
    size: u64,
    mtime: f64,
    is_video: bool,
}

fn walk_media_dir(root: &Path, recursive: bool, skip_norm: Option<&str>) -> Vec<MediaEntry> {
    let mut stack = vec![root.to_path_buf()];
    let mut out = Vec::new();
    while let Some(dir) = stack.pop() {
        let dir_str = dir.to_string_lossy().into_owned();
        if let Some(sk) = skip_norm {
            if is_under(&norm_key(&dir_str), sk) {
                continue;
            }
        }
        let rd = match fs::read_dir(&dir) {
            Ok(r) => r,
            Err(_) => continue,
        };
        for entry in rd.flatten() {
            let ft = match entry.file_type() {
                Ok(t) => t,
                Err(_) => continue,
            };
            let p = entry.path();
            if ft.is_dir() {
                if !recursive {
                    continue;
                }
                let name = entry.file_name().to_string_lossy().into_owned();
                if should_skip_dir_name(&name) {
                    continue;
                }
                stack.push(p);
            } else if ft.is_file() {
                let ext = ext_lower(&p);
                let is_vid = match classify_media(&ext) {
                    Some(v) => v,
                    None => continue,
                };
                let md = match entry.metadata() {
                    Ok(m) => m,
                    Err(_) => continue,
                };
                let size = md.len();
                if size == 0 {
                    continue;
                }
                let mt = md.modified().map(mtime_f64).unwrap_or(0.0);
                out.push(MediaEntry {
                    path: p.to_string_lossy().into_owned(),
                    parent: dir_str.clone(),
                    size,
                    mtime: mt,
                    is_video: is_vid,
                });
            }
        }
    }
    out
}

/// Estadísticas recursivas rápidas de medios dentro de una carpeta.
pub fn fm_folder_stats_impl(root_str: &str, recursive: bool) -> (u64, u64, u64, u64) {
    let entries = walk_media_dir(Path::new(root_str), recursive, None);
    let mut fotos: u64 = 0;
    let mut videos: u64 = 0;
    let mut bytes: u64 = 0;
    for e in &entries {
        if e.is_video {
            videos += 1;
        } else {
            fotos += 1;
        }
        bytes = bytes.saturating_add(e.size);
    }
    (entries.len() as u64, fotos, videos, bytes)
}

fn partial_sha256(path: &str, size: u64) -> Option<[u8; 32]> {
    let mut f = File::open(path).ok()?;
    let mut h = Sha256::new();
    h.update(size.to_le_bytes());
    let mut buf = vec![0u8; SAMPLE_BYTES];
    if size <= (SAMPLE_BYTES as u64) * 3 {
        loop {
            let n = f.read(&mut buf).ok()?;
            if n == 0 {
                break;
            }
            h.update(&buf[..n]);
        }
    } else {
        let offsets = [
            0u64,
            (size / 2).saturating_sub((SAMPLE_BYTES / 2) as u64),
            size.saturating_sub(SAMPLE_BYTES as u64),
        ];
        for off in offsets {
            f.seek(SeekFrom::Start(off)).ok()?;
            let n = f.read(&mut buf).ok()?;
            if n > 0 {
                h.update(&buf[..n]);
            }
        }
    }
    let digest = h.finalize();
    let mut out = [0u8; 32];
    out.copy_from_slice(&digest);
    Some(out)
}

fn full_sha256_hex(path: &str) -> Option<String> {
    let f = File::open(path).ok()?;
    let mut reader = BufReader::with_capacity(SHA_BUF, f);
    let mut h = Sha256::new();
    let mut buf = vec![0u8; SHA_BUF];
    loop {
        let n = reader.read(&mut buf).ok()?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
    }
    Some(hex::encode(h.finalize()))
}

/// Busca duplicados EXACTOS (SHA-256) de todos los medios en `origin_dir`
/// dentro de `target_dirs` (excluyendo cualquier archivo dentro de `origin_dir`).
/// Devuelve: `Vec<(origin_path, sha256_hex, size_bytes, is_video, Vec<(dup_path, dup_parent_dir, size, mtime)>)>`.
pub fn fm_find_dups_against_impl(
    origin_dir: &str,
    target_dirs: &[String],
    recursive: bool,
) -> Vec<(String, String, u64, bool, Vec<(String, String, u64, f64)>)> {
    let origin_norm = norm_key(origin_dir);
    let origin_entries = walk_media_dir(Path::new(origin_dir), recursive, None);
    if origin_entries.is_empty() {
        return Vec::new();
    }

    // 1) Pre-filtro por tamaño: solo interesan archivos destino cuyo tamaño exista en origin_dir
    let origin_sizes: HashSet<u64> = origin_entries.iter().map(|e| e.size).collect();

    // Escanear todas las carpetas destino en paralelo (excluyendo estrictamente origin_dir)
    let target_entries_raw: Vec<MediaEntry> = target_dirs
        .par_iter()
        .flat_map(|td| {
            let td_norm = norm_key(td);
            if td_norm == origin_norm {
                return Vec::new();
            }
            walk_media_dir(Path::new(td), true, Some(&origin_norm))
        })
        .filter(|e| origin_sizes.contains(&e.size))
        .collect();

    if target_entries_raw.is_empty() {
        return Vec::new();
    }

    // Deduplicar rutas destino en caso de carpetas solapadas
    let mut vistos_dest: HashSet<String> = HashSet::new();
    let mut target_entries: Vec<MediaEntry> = Vec::with_capacity(target_entries_raw.len());
    for e in target_entries_raw {
        let k = norm_key(&e.path);
        if vistos_dest.insert(k) {
            target_entries.push(e);
        }
    }

    let matched_sizes: HashSet<u64> = target_entries.iter().map(|e| e.size).collect();
    let orig_cand: Vec<&MediaEntry> = origin_entries
        .iter()
        .filter(|e| matched_sizes.contains(&e.size))
        .collect();

    // 2) Huella parcial 64 KB en paralelo (Rayon)
    let orig_partials: Vec<(&MediaEntry, Option<[u8; 32]>)> = orig_cand
        .par_iter()
        .map(|&e| (e, partial_sha256(&e.path, e.size)))
        .collect();
    let mut partial_set: HashSet<[u8; 32]> = HashSet::new();
    for (_, ph) in &orig_partials {
        if let Some(h) = ph {
            partial_set.insert(*h);
        }
    }

    let target_partials: Vec<(&MediaEntry, [u8; 32])> = target_entries
        .par_iter()
        .filter_map(|e| {
            let h = partial_sha256(&e.path, e.size)?;
            if partial_set.contains(&h) {
                Some((e, h))
            } else {
                None
            }
        })
        .collect();

    if target_partials.is_empty() {
        return Vec::new();
    }

    let hit_partials: HashSet<[u8; 32]> = target_partials.iter().map(|(_, h)| *h).collect();

    // 3) Verificación SHA-256 completa en paralelo (solo colisiones parciales: 0 falsos positivos)
    let orig_full: Vec<(&MediaEntry, String)> = orig_partials
        .into_par_iter()
        .filter_map(|(e, ph)| {
            let h = ph?;
            if !hit_partials.contains(&h) {
                return None;
            }
            let full = full_sha256_hex(&e.path)?;
            Some((e, full))
        })
        .collect();

    // Guardar una referencia canónica en origin_dir por cada SHA-256
    let mut orig_by_hash: HashMap<String, &MediaEntry> = HashMap::new();
    for (e, h) in orig_full {
        orig_by_hash.entry(h).or_insert(e);
    }
    if orig_by_hash.is_empty() {
        return Vec::new();
    }

    let target_full: Vec<(&MediaEntry, String)> = target_partials
        .into_par_iter()
        .filter_map(|(e, _)| {
            let full = full_sha256_hex(&e.path)?;
            if orig_by_hash.contains_key(&full) {
                Some((e, full))
            } else {
                None
            }
        })
        .collect();

    let mut dups_by_hash: HashMap<String, Vec<(String, String, u64, f64)>> = HashMap::new();
    for (e, h) in target_full {
        dups_by_hash
            .entry(h)
            .or_default()
            .push((e.path.clone(), e.parent.clone(), e.size, e.mtime));
    }

    let mut res: Vec<(String, String, u64, bool, Vec<(String, String, u64, f64)>)> = dups_by_hash
        .into_iter()
        .filter_map(|(h, mut copies)| {
            let orig = orig_by_hash.get(&h)?;
            copies.sort_by(|a, b| a.0.to_ascii_lowercase().cmp(&b.0.to_ascii_lowercase()));
            Some((orig.path.clone(), h, orig.size, orig.is_video, copies))
        })
        .collect();

    // Ordenar por espacio recuperable descendente
    res.sort_by(|a, b| {
        let ba = a.2.saturating_mul(a.4.len() as u64);
        let bb = b.2.saturating_mul(b.4.len() as u64);
        bb.cmp(&ba).then_with(|| a.0.cmp(&b.0))
    });
    res
}

/// Obtiene hasta `max_per_dir` muestras de fotos/vídeos por carpeta en paralelo (Rayon)
/// para construir el mosaico 2×2 de cada tarjeta de carpeta (BFS acotado hasta profundidad 5
/// para cubrir carpetas anidadas como Google Takeout sin escanear discos enteros).
pub fn fm_folder_previews_impl(
    dir_paths: &[String],
    max_per_dir: usize,
) -> Vec<(String, Vec<(String, bool)>)> {
    use std::collections::VecDeque;
    let lim = max_per_dir.clamp(1, 8);
    const MAX_DEPTH: usize = 5;
    const MAX_DIRS_VISITED: usize = 80;

    dir_paths
        .par_iter()
        .map(|d| {
            let mut muestras: Vec<(String, bool)> = Vec::with_capacity(lim);
            let mut queue: VecDeque<(PathBuf, usize)> = VecDeque::new();
            queue.push_back((PathBuf::from(d), 0));
            let mut visited: usize = 0;

            while let Some((cur_dir, depth)) = queue.pop_front() {
                if muestras.len() >= lim || visited >= MAX_DIRS_VISITED {
                    break;
                }
                visited += 1;
                let rd = match fs::read_dir(&cur_dir) {
                    Ok(r) => r,
                    Err(_) => continue,
                };
                let mut child_dirs: Vec<PathBuf> = Vec::new();
                for entry in rd.flatten() {
                    let ft = match entry.file_type() {
                        Ok(t) => t,
                        Err(_) => continue,
                    };
                    let p = entry.path();
                    if ft.is_file() {
                        let ext = ext_lower(&p);
                        if let Some(is_vid) = classify_media(&ext) {
                            muestras.push((p.to_string_lossy().into_owned(), is_vid));
                            if muestras.len() >= lim {
                                break;
                            }
                        }
                    } else if ft.is_dir() && depth < MAX_DEPTH && child_dirs.len() < 12 {
                        let nom = entry.file_name().to_string_lossy().into_owned();
                        if !should_skip_dir_name(&nom) {
                            child_dirs.push(p);
                        }
                    }
                }
                if muestras.len() < lim {
                    for sub in child_dirs {
                        queue.push_back((sub, depth + 1));
                    }
                }
            }
            (d.clone(), muestras)
        })
        .collect()
}

/// Crea una subcarpeta nueva validando el nombre para evitar caracteres inválidos o traversal.
pub fn fm_create_folder_impl(parent_dir: &str, name: &str) -> (bool, String, String) {
    let parent = Path::new(parent_dir.trim());
    if !parent.is_dir() {
        return (false, String::new(), "La carpeta padre no existe o no es accesible.".to_string());
    }
    let clean = name.trim().trim_end_matches('.');
    if clean.is_empty() || clean == "." || clean == ".." {
        return (false, String::new(), "Escribe un nombre válido para la carpeta.".to_string());
    }
    const FORBIDDEN: [char; 9] = ['\\', '/', ':', '*', '?', '"', '<', '>', '|'];
    if clean.chars().any(|c| FORBIDDEN.contains(&c) || c.is_control()) {
        return (
            false,
            String::new(),
            "El nombre contiene caracteres no permitidos en Windows.".to_string(),
        );
    }
    let target = parent.join(clean);
    if target.exists() {
        return (false, String::new(), format!("Ya existe una carpeta o archivo llamado «{}».", clean));
    }
    match fs::create_dir(&target) {
        Ok(()) => (true, target.to_string_lossy().into_owned(), String::new()),
        Err(e) => (false, String::new(), format!("No se pudo crear la carpeta: {}", e)),
    }
}

fn unique_dest_path(dest_dir: &Path, file_name: &str) -> PathBuf {
    let cand = dest_dir.join(file_name);
    if !cand.exists() {
        return cand;
    }
    let p = Path::new(file_name);
    let stem = p.file_stem().and_then(|s| s.to_str()).unwrap_or(file_name);
    let ext = p.extension().and_then(|s| s.to_str());
    for i in 2..10_000u32 {
        let alt_name = match ext {
            Some(e) if !e.is_empty() => format!("{} ({}).{}", stem, i, e),
            _ => format!("{} ({})", stem, i),
        };
        let alt = dest_dir.join(alt_name);
        if !alt.exists() {
            return alt;
        }
    }
    dest_dir.join(format!("{}_movido", file_name))
}

/// Mueve archivos multimedia (solo fotos y vídeos) a `dest_dir` sin sobrescribir archivos existentes.
/// Usa `fs::rename` en la misma unidad y `fs::copy + remove_file` entre discos distintos.
pub fn fm_move_files_impl(
    paths: &[String],
    dest_dir: &str,
) -> Vec<(String, String, bool, String)> {
    let dest = Path::new(dest_dir.trim());
    if !dest.is_dir() {
        return paths
            .iter()
            .map(|p| (p.clone(), String::new(), false, "La carpeta destino no existe.".to_string()))
            .collect();
    }
    let dest_norm = norm_key(dest_dir.trim());
    let mut results = Vec::with_capacity(paths.len());

    for src_str in paths {
        let src = Path::new(src_str);
        if !src.is_file() {
            results.push((src_str.clone(), String::new(), false, "El archivo ya no existe.".to_string()));
            continue;
        }
        let ext = ext_lower(src);
        if classify_media(&ext).is_none() {
            results.push((src_str.clone(), String::new(), false, "Solo se pueden mover fotos y vídeos.".to_string()));
            continue;
        }
        if let Some(parent) = src.parent() {
            if norm_key(&parent.to_string_lossy()) == dest_norm {
                results.push((src_str.clone(), src_str.clone(), false, "El archivo ya está en esa carpeta.".to_string()));
                continue;
            }
        }
        let fname = match src.file_name().and_then(|s| s.to_str()) {
            Some(f) if !f.is_empty() => f,
            _ => {
                results.push((src_str.clone(), String::new(), false, "Nombre de archivo inválido.".to_string()));
                continue;
            }
        };
        let dst = unique_dest_path(dest, fname);
        let dst_str = dst.to_string_lossy().into_owned();
        match fs::rename(src, &dst) {
            Ok(()) => results.push((src_str.clone(), dst_str, true, String::new())),
            Err(_) => {
                // Posible movimiento entre unidades distintas (p. ej. C:\ -> F:\)
                match fs::copy(src, &dst) {
                    Ok(_) => match fs::remove_file(src) {
                        Ok(()) => results.push((src_str.clone(), dst_str, true, String::new())),
                        Err(e) => {
                            let _ = fs::remove_file(&dst);
                            results.push((src_str.clone(), String::new(), false, format!("No se pudo completar el movimiento: {}", e)));
                        }
                    },
                    Err(e) => results.push((src_str.clone(), String::new(), false, format!("No se pudo mover: {}", e))),
                }
            }
        }
    }
    results
}

fn validate_folder_name(name: &str) -> Result<String, String> {
    let clean = name.trim().trim_end_matches('.');
    if clean.is_empty() || clean == "." || clean == ".." {
        return Err("Escribe un nombre válido para la carpeta.".to_string());
    }
    const FORBIDDEN: [char; 9] = ['\\', '/', ':', '*', '?', '"', '<', '>', '|'];
    if clean.chars().any(|c| FORBIDDEN.contains(&c) || c.is_control()) {
        return Err("El nombre contiene caracteres no permitidos en Windows.".to_string());
    }
    Ok(clean.to_string())
}

fn unique_dest_dir(dest_parent: &Path, dir_name: &str) -> PathBuf {
    let cand = dest_parent.join(dir_name);
    if !cand.exists() {
        return cand;
    }
    for i in 2..10_000u32 {
        let alt = dest_parent.join(format!("{} ({})", dir_name, i));
        if !alt.exists() {
            return alt;
        }
    }
    dest_parent.join(format!("{}_movida", dir_name))
}

fn copy_dir_recursive(src: &Path, dst: &Path) -> std::io::Result<()> {
    fs::create_dir_all(dst)?;
    for entry in fs::read_dir(src)? {
        let entry = entry?;
        let ft = entry.file_type()?;
        let sp = entry.path();
        let dp = dst.join(entry.file_name());
        if ft.is_dir() {
            copy_dir_recursive(&sp, &dp)?;
        } else if ft.is_file() {
            fs::copy(&sp, &dp)?;
        }
    }
    Ok(())
}

/// Renombra una carpeta real en disco sin permitir traversal ni sobrescrituras.
pub fn fm_rename_folder_impl(folder_path: &str, new_name: &str) -> (bool, String, String) {
    let src = Path::new(folder_path.trim());
    if !src.is_dir() {
        return (false, String::new(), "La carpeta no existe o no es accesible.".to_string());
    }
    let clean = match validate_folder_name(new_name) {
        Ok(n) => n,
        Err(e) => return (false, String::new(), e),
    };
    let parent = match src.parent() {
        Some(p) if !p.as_os_str().is_empty() => p,
        _ => return (false, String::new(), "No se puede renombrar una unidad raíz.".to_string()),
    };
    let dst = parent.join(&clean);
    let src_str = src.to_string_lossy().into_owned();
    let dst_str = dst.to_string_lossy().into_owned();
    if src_str == dst_str {
        return (true, dst_str, String::new());
    }
    let solo_mayus = norm_key(&src_str) == norm_key(&dst_str);
    if !solo_mayus && dst.exists() {
        return (false, String::new(), format!("Ya existe una carpeta llamada «{}».", clean));
    }
    if solo_mayus {
        // Windows NTFS requiere paso intermedio cuando solo cambia mayúsculas/minúsculas
        let tmp = parent.join(format!(".visionai_ren_{}", std::process::id()));
        if let Err(e) = fs::rename(src, &tmp) {
            return (false, String::new(), format!("No se pudo renombrar la carpeta: {}", e));
        }
        match fs::rename(&tmp, &dst) {
            Ok(()) => (true, dst_str, String::new()),
            Err(e) => {
                let _ = fs::rename(&tmp, src);
                (false, String::new(), format!("No se pudo renombrar la carpeta: {}", e))
            }
        }
    } else {
        match fs::rename(src, &dst) {
            Ok(()) => (true, dst_str, String::new()),
            Err(e) => (false, String::new(), format!("No se pudo renombrar la carpeta: {}", e)),
        }
    }
}

/// Mueve carpetas enteras en disco a `dest_dir` (mismo disco o entre discos),
/// bloqueando ciclos (mover dentro de sí misma o de un descendiente).
pub fn fm_move_folders_impl(
    folder_paths: &[String],
    dest_dir: &str,
) -> Vec<(String, String, bool, String)> {
    let dest = Path::new(dest_dir.trim());
    if !dest.is_dir() {
        return folder_paths
            .iter()
            .map(|p| (p.clone(), String::new(), false, "La carpeta destino no existe.".to_string()))
            .collect();
    }
    let dest_norm = norm_key(dest_dir.trim());
    let mut results = Vec::with_capacity(folder_paths.len());

    for src_str in folder_paths {
        let src = Path::new(src_str.trim());
        if !src.is_dir() {
            results.push((src_str.clone(), String::new(), false, "La carpeta ya no existe.".to_string()));
            continue;
        }
        let src_norm = norm_key(src_str.trim());
        if is_under(&dest_norm, &src_norm) {
            results.push((
                src_str.clone(),
                String::new(),
                false,
                "No puedes mover una carpeta dentro de sí misma ni de sus subcarpetas.".to_string(),
            ));
            continue;
        }
        if let Some(parent) = src.parent() {
            if norm_key(&parent.to_string_lossy()) == dest_norm {
                results.push((src_str.clone(), src_str.clone(), false, "La carpeta ya está en ese destino.".to_string()));
                continue;
            }
        }
        let dname = match src.file_name().and_then(|s| s.to_str()) {
            Some(f) if !f.is_empty() => f,
            _ => {
                results.push((src_str.clone(), String::new(), false, "Nombre de carpeta inválido.".to_string()));
                continue;
            }
        };
        let dst = unique_dest_dir(dest, dname);
        let dst_str = dst.to_string_lossy().into_owned();
        match fs::rename(src, &dst) {
            Ok(()) => results.push((src_str.clone(), dst_str, true, String::new())),
            Err(_) => match copy_dir_recursive(src, &dst) {
                Ok(()) => match fs::remove_dir_all(src) {
                    Ok(()) => results.push((src_str.clone(), dst_str, true, String::new())),
                    Err(e) => {
                        let _ = fs::remove_dir_all(&dst);
                        results.push((src_str.clone(), String::new(), false, format!("No se pudo completar el movimiento: {}", e)));
                    }
                },
                Err(e) => {
                    let _ = fs::remove_dir_all(&dst);
                    results.push((src_str.clone(), String::new(), false, format!("No se pudo mover la carpeta: {}", e)));
                }
            },
        }
    }
    results
}

/// Lista recursivamente todos los archivos de imagen/vídeo dentro de una carpeta.
pub fn fm_list_media_recursive_impl(root_str: &str) -> Vec<(String, bool, u64, f64)> {
    walk_media_dir(Path::new(root_str.trim()), true, None)
        .into_iter()
        .map(|e| (e.path, e.is_video, e.size, e.mtime))
        .collect()
}
