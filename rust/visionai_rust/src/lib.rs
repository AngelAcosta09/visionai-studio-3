//! Módulo PyO3 `visionai_rust` (Fase 6 + optimizaciones P1/P2).
//! Toda operación paralela o de E/S libera el GIL con `py.allow_threads`.

mod scanner;
mod similarity;
mod thumbs;

use pyo3::prelude::*;
use pyo3::types::PyBytes;

#[pyfunction]
fn scan_media_fast(
    py: Python<'_>,
    root: String,
    exts: Vec<String>,
) -> Vec<(String, u64, f64, bool)> {
    py.allow_threads(|| scanner::scan_media_fast_impl(&root, &exts))
}

#[pyfunction]
fn scan_media_filtered(
    py: Python<'_>,
    root: String,
    exts: Vec<String>,
    excluded_dirs: Vec<String>,
    ignore_names: Vec<String>,
    probe_dims: bool,
) -> Vec<(String, u64, f64, bool, Option<u32>, Option<u32>)> {
    py.allow_threads(|| {
        scanner::scan_media_filtered_impl(&root, &exts, &excluded_dirs, &ignore_names, probe_dims)
    })
}

#[pyfunction]
fn probe_image_dims_batch(
    py: Python<'_>,
    paths: Vec<String>,
) -> Vec<(Option<u32>, Option<u32>)> {
    py.allow_threads(|| scanner::probe_image_dims_batch_impl(&paths))
}

#[pyfunction]
fn sha256_batch(py: Python<'_>, paths: Vec<String>) -> Vec<Option<String>> {
    py.allow_threads(|| scanner::sha256_batch_impl(&paths))
}

#[pyfunction]
fn fingerprint_batch(
    py: Python<'_>,
    jobs: Vec<(String, u64, i64)>,
    partial: bool,
) -> Vec<(Option<String>, u64)> {
    py.allow_threads(|| scanner::fingerprint_batch_impl(&jobs, partial))
}

#[pyfunction]
fn thumb_bytes_fast<'py>(
    py: Python<'py>,
    src: String,
    max_side: u32,
    quality: u8,
) -> Option<Bound<'py, PyBytes>> {
    let bytes = py.allow_threads(|| thumbs::thumb_bytes_fast_impl(&src, max_side, quality))?;
    Some(PyBytes::new(py, &bytes))
}

#[pyfunction]
fn generate_thumbs_batch(
    py: Python<'_>,
    jobs: Vec<(String, String, u32, u8)>,
) -> Vec<String> {
    py.allow_threads(|| thumbs::generate_thumbs_batch_impl(&jobs))
}

#[pyfunction]
fn phash_batch(py: Python<'_>, paths: Vec<String>) -> Vec<Option<u64>> {
    py.allow_threads(|| thumbs::phash_batch_impl(&paths))
}

#[pyfunction]
fn find_phash_pairs(
    py: Python<'_>,
    items: Vec<(i64, u64)>,
    max_dist: u32,
) -> Vec<(i64, i64, u32)> {
    py.allow_threads(|| similarity::find_phash_pairs_impl(&items, max_dist))
}

#[pyfunction]
fn order_by_similarity(
    py: Python<'_>,
    ids: Vec<i64>,
    flat_embeddings: Vec<f32>,
    dim: usize,
) -> Vec<i64> {
    py.allow_threads(|| similarity::order_by_similarity_impl(&ids, &flat_embeddings, dim))
}

#[pyfunction]
fn order_by_similarity_bytes(
    py: Python<'_>,
    ids: Vec<i64>,
    flat_bytes: &[u8],
    dim: usize,
) -> Vec<i64> {
    let flat: Vec<f32> = flat_bytes
        .chunks_exact(4)
        .map(|c| f32::from_le_bytes([c[0], c[1], c[2], c[3]]))
        .collect();
    py.allow_threads(|| similarity::order_by_similarity_impl(&ids, &flat, dim))
}

#[pymodule]
fn visionai_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(scan_media_fast, m)?)?;
    m.add_function(wrap_pyfunction!(scan_media_filtered, m)?)?;
    m.add_function(wrap_pyfunction!(probe_image_dims_batch, m)?)?;
    m.add_function(wrap_pyfunction!(sha256_batch, m)?)?;
    m.add_function(wrap_pyfunction!(fingerprint_batch, m)?)?;
    m.add_function(wrap_pyfunction!(thumb_bytes_fast, m)?)?;
    m.add_function(wrap_pyfunction!(generate_thumbs_batch, m)?)?;
    m.add_function(wrap_pyfunction!(phash_batch, m)?)?;
    m.add_function(wrap_pyfunction!(find_phash_pairs, m)?)?;
    m.add_function(wrap_pyfunction!(order_by_similarity, m)?)?;
    m.add_function(wrap_pyfunction!(order_by_similarity_bytes, m)?)?;
    Ok(())
}
