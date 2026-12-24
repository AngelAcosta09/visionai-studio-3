//! Subfase 6.2 + P1: generación rápida de miniaturas JPEG en memoria y en lote
//! (`zune-jpeg` SIMD + EXIF `kamadak-exif` + `fast_image_resize` AVX2/SSE4.1)
//! y cálculo paralelo de pHash 64-bit.
//! Formatos RAW/HEIC/vídeo devuelven None / "unsupported" para fallback Python.

use std::fs::{self, File};
use std::io::{BufReader, Cursor};
use std::path::Path;
use std::sync::atomic::{AtomicU64, Ordering};

use exif::{In, Reader, Tag};
use fast_image_resize::images::Image as FirImage;
use fast_image_resize::{PixelType, Resizer};
use image::codecs::jpeg::JpegEncoder;
use image::{DynamicImage, RgbImage};
use rayon::prelude::*;
use zune_jpeg::zune_core::colorspace::ColorSpace;
use zune_jpeg::zune_core::options::DecoderOptions;
use zune_jpeg::JpegDecoder;

const SUPPORTED_IMG_EXTS: &[&str] = &[".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"];
const JPEG_EXTS: &[&str] = &[".jpg", ".jpeg"];
static TMP_SEQ: AtomicU64 = AtomicU64::new(1);

fn ext_lower(path: &Path) -> Option<String> {
    path.extension()
        .and_then(|s| s.to_str())
        .map(|e| format!(".{}", e.to_ascii_lowercase()))
}

fn is_supported_image(path: &Path) -> bool {
    ext_lower(path)
        .map(|e| SUPPORTED_IMG_EXTS.contains(&e.as_str()))
        .unwrap_or(false)
}

fn read_exif_orientation_from_bytes(data: &[u8]) -> u32 {
    let mut cur = Cursor::new(data);
    let exif = match Reader::new().read_from_container(&mut cur) {
        Ok(e) => e,
        Err(_) => return 1,
    };
    exif.get_field(Tag::Orientation, In::PRIMARY)
        .and_then(|f| f.value.get_uint(0))
        .unwrap_or(1)
}

fn read_exif_orientation(path: &Path) -> u32 {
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

fn apply_orientation(img: DynamicImage, orientation: u32) -> DynamicImage {
    match orientation {
        2 => img.fliph(),
        3 => img.rotate180(),
        4 => img.flipv(),
        5 => img.rotate90().fliph(),
        6 => img.rotate90(),
        7 => img.rotate270().fliph(),
        8 => img.rotate270(),
        _ => img,
    }
}

/// Decodifica RGB8 orientado por EXIF usando `zune-jpeg` para JPEG (una sola
/// lectura de archivo + decodificador SIMD) y `image::open` como respaldo.
fn decode_rgb_oriented(path: &Path) -> Option<(u32, u32, Vec<u8>)> {
    let ext = ext_lower(path)?;
    if !SUPPORTED_IMG_EXTS.contains(&ext.as_str()) {
        return None;
    }

    if JPEG_EXTS.contains(&ext.as_str()) {
        if let Ok(data) = fs::read(path) {
            let orient = read_exif_orientation_from_bytes(&data);
            let opts = DecoderOptions::default().jpeg_set_out_colorspace(ColorSpace::RGB);
            let mut dec = JpegDecoder::new_with_options(data.as_slice(), opts);
            if let Ok(pixels) = dec.decode() {
                if let Some(info) = dec.info() {
                    let w = info.width as u32;
                    let h = info.height as u32;
                    if w > 0 && h > 0 && pixels.len() == (w as usize) * (h as usize) * 3 {
                        if orient == 1 {
                            return Some((w, h, pixels));
                        }
                        if let Some(rgb) = RgbImage::from_raw(w, h, pixels) {
                            let rot = apply_orientation(DynamicImage::ImageRgb8(rgb), orient).to_rgb8();
                            let (rw, rh) = rot.dimensions();
                            return Some((rw, rh, rot.into_raw()));
                        }
                    }
                }
            }
        }
    }

    let img = image::open(path).ok()?;
    let orient = read_exif_orientation(path);
    let rgb = apply_orientation(img, orient).to_rgb8();
    let (w, h) = rgb.dimensions();
    if w == 0 || h == 0 {
        return None;
    }
    Some((w, h, rgb.into_raw()))
}

fn encode_thumb_rgb(w: u32, h: u32, raw_rgb: Vec<u8>, max_side: u32, quality: u8) -> Option<Vec<u8>> {
    if w == 0 || h == 0 || max_side == 0 {
        return None;
    }
    let scale = (max_side as f64 / w.max(h) as f64).min(1.0);
    let nw = ((w as f64 * scale).round() as u32).max(1);
    let nh = ((h as f64 * scale).round() as u32).max(1);

    let out_buf: Vec<u8> = if nw == w && nh == h {
        raw_rgb
    } else {
        let src_fir = FirImage::from_vec_u8(w, h, raw_rgb, PixelType::U8x3).ok()?;
        let mut dst_fir = FirImage::new(nw, nh, PixelType::U8x3);
        let mut resizer = Resizer::new();
        resizer.resize(&src_fir, &mut dst_fir, None).ok()?;
        dst_fir.into_vec()
    };

    let mut jpeg = Vec::with_capacity(((nw * nh) as usize / 6).max(4096));
    let mut enc = JpegEncoder::new_with_quality(&mut jpeg, quality);
    enc.encode(&out_buf, nw, nh, image::ExtendedColorType::Rgb8)
        .ok()?;
    Some(jpeg)
}

/// Genera miniatura JPEG directamente en memoria (ideal para `/thumb/` sin GIL).
pub fn thumb_bytes_fast_impl(src: &str, max_side: u32, quality: u8) -> Option<Vec<u8>> {
    let path = Path::new(src);
    if !is_supported_image(path) {
        return None;
    }
    let (w, h, rgb) = decode_rgb_oriented(path)?;
    encode_thumb_rgb(w, h, rgb, max_side, quality)
}

fn generate_one_thumb(src: &str, dst: &str, max_side: u32, quality: u8) -> String {
    let src_path = Path::new(src);
    if !is_supported_image(src_path) {
        return "unsupported".to_string();
    }
    let jpeg = match thumb_bytes_fast_impl(src, max_side, quality) {
        Some(b) => b,
        None => return "error".to_string(),
    };

    let dst_path = Path::new(dst);
    if let Some(parent) = dst_path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let seq = TMP_SEQ.fetch_add(1, Ordering::Relaxed);
    let tmp_name = format!(".thumb-{}-{}.part", std::process::id(), seq);
    let tmp_path = dst_path
        .parent()
        .map(|p| p.join(&tmp_name))
        .unwrap_or_else(|| dst_path.with_extension("jpg.tmp"));

    if fs::write(&tmp_path, &jpeg).is_err() {
        let _ = fs::remove_file(&tmp_path);
        return "error".to_string();
    }
    if fs::rename(&tmp_path, dst_path).is_err() {
        // En Windows rename falla si el destino ya existe: sustituir limpiamente
        let _ = fs::remove_file(dst_path);
        if fs::rename(&tmp_path, dst_path).is_err() {
            let _ = fs::remove_file(&tmp_path);
            return "error".to_string();
        }
    }
    "ok".to_string()
}

pub fn generate_thumbs_batch_impl(jobs: &[(String, String, u32, u8)]) -> Vec<String> {
    jobs.par_iter()
        .map(|(src, dst, max_side, quality)| generate_one_thumb(src, dst, *max_side, *quality))
        .collect()
}

/// pHash DCT 64-bit (32x32 escala de grises -> DCT 2D -> subbloque 8x8 -> mediana).
fn phash_one(path: &Path) -> Option<u64> {
    let (w, h, rgb) = decode_rgb_oriented(path)?;
    let src_fir = FirImage::from_vec_u8(w, h, rgb, PixelType::U8x3).ok()?;
    let mut dst_fir = FirImage::new(32, 32, PixelType::U8x3);
    let mut resizer = Resizer::new();
    resizer.resize(&src_fir, &mut dst_fir, None).ok()?;
    let buf = dst_fir.buffer();

    let mut pixels = [[0.0f64; 32]; 32];
    for y in 0..32 {
        for x in 0..32 {
            let idx = (y * 32 + x) * 3;
            let r = buf[idx] as f64;
            let g = buf[idx + 1] as f64;
            let b = buf[idx + 2] as f64;
            // Luminancia Rec.601 (igual que PIL convert("L"))
            pixels[y][x] = 0.299 * r + 0.587 * g + 0.114 * b;
        }
    }

    // DCT-II 1D separable sobre las 8 bajas frecuencias
    let pi_over_32 = std::f64::consts::PI / 32.0;
    let mut cos_tbl = [[0.0f64; 32]; 8];
    for k in 0..8 {
        for n in 0..32 {
            cos_tbl[k][n] = ((n as f64 + 0.5) * k as f64 * pi_over_32).cos();
        }
    }
    let mut tmp = [[0.0f64; 8]; 32];
    for y in 0..32 {
        for u in 0..8 {
            let mut s = 0.0;
            for x in 0..32 {
                s += pixels[y][x] * cos_tbl[u][x];
            }
            tmp[y][u] = s;
        }
    }
    let mut dct = [0.0f64; 64];
    for v in 0..8 {
        for u in 0..8 {
            let mut s = 0.0;
            for y in 0..32 {
                s += tmp[y][u] * cos_tbl[v][y];
            }
            dct[v * 8 + u] = s;
        }
    }
    let mut sorted = dct;
    sorted.sort_by(|a, b| a.total_cmp(b));
    let median = 0.5 * (sorted[31] + sorted[32]);
    let mut bits: u64 = 0;
    for (i, val) in dct.iter().enumerate() {
        if *val > median {
            bits |= 1u64 << (63 - i);
        }
    }
    Some(bits)
}

pub fn phash_batch_impl(paths: &[String]) -> Vec<Option<u64>> {
    paths
        .par_iter()
        .map(|p| phash_one(Path::new(p)))
        .collect()
}
