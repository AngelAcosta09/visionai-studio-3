//! Subfase 6.2: generación paralela de miniaturas JPEG (EXIF + fast_image_resize
//! + escritura atómica .tmp -> rename) y cálculo de pHash 64-bit.
//! Formatos RAW/HEIC/vídeo devuelven "unsupported" / None para fallback Python.

use std::fs::{self, File};
use std::io::BufReader;
use std::path::Path;

use exif::{In, Reader, Tag};
use fast_image_resize::images::Image as FirImage;
use fast_image_resize::{PixelType, Resizer};
use image::codecs::jpeg::JpegEncoder;
use image::{DynamicImage, GenericImageView};
use rayon::prelude::*;

const SUPPORTED_IMG_EXTS: &[&str] = &[".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"];

fn is_supported_image(path: &Path) -> bool {
    let ext = match path.extension().and_then(|s| s.to_str()) {
        Some(e) => format!(".{}", e.to_ascii_lowercase()),
        None => return false,
    };
    SUPPORTED_IMG_EXTS.contains(&ext.as_str())
}

fn read_exif_orientation(path: &Path) -> u32 {
    let file = match File::open(path) {
        Ok(f) => f,
        Err(_) => return 1,
    };
    let mut reader = BufReader::new(file);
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

fn load_oriented(path: &Path) -> Option<DynamicImage> {
    if !is_supported_image(path) {
        return None;
    }
    let img = image::open(path).ok()?;
    let orient = read_exif_orientation(path);
    Some(apply_orientation(img, orient))
}

fn generate_one_thumb(src: &str, dst: &str, max_side: u32, quality: u8) -> String {
    let src_path = Path::new(src);
    if !is_supported_image(src_path) {
        return "unsupported".to_string();
    }
    let img = match load_oriented(src_path) {
        Some(i) => i,
        None => return "error".to_string(),
    };
    let (w, h) = img.dimensions();
    if w == 0 || h == 0 {
        return "error".to_string();
    }
    let scale = (max_side as f64 / w.max(h) as f64).min(1.0);
    let nw = ((w as f64 * scale).round() as u32).max(1);
    let nh = ((h as f64 * scale).round() as u32).max(1);

    let rgb = img.to_rgb8();
    let src_fir = match FirImage::from_vec_u8(w, h, rgb.into_raw(), PixelType::U8x3) {
        Ok(i) => i,
        Err(_) => return "error".to_string(),
    };
    let mut dst_fir = FirImage::new(nw, nh, PixelType::U8x3);
    let mut resizer = Resizer::new();
    if resizer.resize(&src_fir, &mut dst_fir, None).is_err() {
        return "error".to_string();
    }

    let dst_path = Path::new(dst);
    if let Some(parent) = dst_path.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let tmp_path = dst_path.with_extension("jpg.tmp");
    {
        let mut out_file = match File::create(&tmp_path) {
            Ok(f) => f,
            Err(_) => return "error".to_string(),
        };
        let mut enc = JpegEncoder::new_with_quality(&mut out_file, quality);
        if enc
            .encode(dst_fir.buffer(), nw, nh, image::ExtendedColorType::Rgb8)
            .is_err()
        {
            let _ = fs::remove_file(&tmp_path);
            return "error".to_string();
        }
    }
    if fs::rename(&tmp_path, dst_path).is_err() {
        let _ = fs::remove_file(&tmp_path);
        return "error".to_string();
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
    let img = load_oriented(path)?;
    let gray = img
        .resize_exact(32, 32, image::imageops::FilterType::CatmullRom)
        .to_luma8();
    let mut pixels = [[0.0f64; 32]; 32];
    for y in 0..32 {
        for x in 0..32 {
            pixels[y][x] = gray.get_pixel(x as u32, y as u32)[0] as f64;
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
