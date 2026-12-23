//! Módulo PyO3 `visionai_rust` (Fase 6).
//! Toda operación paralela libera el GIL con `py.allow_threads`.

mod scanner;
mod similarity;
mod thumbs;

use pyo3::prelude::*;

#[pyfunction]
fn scan_media_fast(
    py: Python<'_>,
    root: String,
    exts: Vec<String>,
) -> Vec<(String, u64, f64, bool)> {
    py.allow_threads(|| scanner::scan_media_fast_impl(&root, &exts))
}

#[pyfunction]
fn sha256_batch(py: Python<'_>, paths: Vec<String>) -> Vec<Option<String>> {
    py.allow_threads(|| scanner::sha256_batch_impl(&paths))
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

#[pymodule]
fn visionai_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(scan_media_fast, m)?)?;
    m.add_function(wrap_pyfunction!(sha256_batch, m)?)?;
    m.add_function(wrap_pyfunction!(generate_thumbs_batch, m)?)?;
    m.add_function(wrap_pyfunction!(phash_batch, m)?)?;
    m.add_function(wrap_pyfunction!(find_phash_pairs, m)?)?;
    m.add_function(wrap_pyfunction!(order_by_similarity, m)?)?;
    Ok(())
}
