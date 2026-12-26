//! Módulo PyO3 `visionai_rust` (Fase 6 + optimizaciones P1/P2).
//! Toda operación paralela o de E/S libera el GIL con `py.allow_threads`.

mod file_manager;
mod hyperglass;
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

#[pyfunction]
fn fm_list_drives(py: Python<'_>) -> Vec<(String, String)> {
    py.allow_threads(file_manager::fm_list_drives_impl)
}

#[pyfunction]
#[pyo3(signature = (path, sort_by="name".to_string(), desc=false, filter_kind="all".to_string(), query="".to_string(), excluded_dirs=None))]
fn fm_list_dir(
    py: Python<'_>,
    path: String,
    sort_by: String,
    desc: bool,
    filter_kind: String,
    query: String,
    excluded_dirs: Option<Vec<String>>,
) -> (
    Vec<(String, String, u64, u64, u64, f64)>,
    Vec<(String, String, bool, u64, f64, String)>,
    Option<String>,
) {
    py.allow_threads(|| {
        file_manager::fm_list_dir_impl(
            &path,
            &sort_by,
            desc,
            &filter_kind,
            &query,
            excluded_dirs.as_deref(),
        )
    })
}

#[pyfunction]
fn fm_folder_stats(py: Python<'_>, root: String, recursive: bool) -> (u64, u64, u64, u64) {
    py.allow_threads(|| file_manager::fm_folder_stats_impl(&root, recursive))
}

#[pyfunction]
fn fm_find_dups_against(
    py: Python<'_>,
    origin_dir: String,
    target_dirs: Vec<String>,
    recursive: bool,
) -> Vec<(String, String, u64, bool, Vec<(String, String, u64, f64)>)> {
    py.allow_threads(|| file_manager::fm_find_dups_against_impl(&origin_dir, &target_dirs, recursive))
}

#[pyfunction]
fn fm_folder_previews(
    py: Python<'_>,
    dir_paths: Vec<String>,
    max_per_dir: usize,
) -> Vec<(String, Vec<(String, bool)>)> {
    py.allow_threads(|| file_manager::fm_folder_previews_impl(&dir_paths, max_per_dir))
}

#[pyfunction]
fn fm_create_folder(py: Python<'_>, parent_dir: String, name: String) -> (bool, String, String) {
    py.allow_threads(|| file_manager::fm_create_folder_impl(&parent_dir, &name))
}

#[pyfunction]
fn fm_move_files(
    py: Python<'_>,
    paths: Vec<String>,
    dest_dir: String,
) -> Vec<(String, String, bool, String)> {
    py.allow_threads(|| file_manager::fm_move_files_impl(&paths, &dest_dir))
}

#[pyfunction]
fn fm_rename_folder(py: Python<'_>, folder_path: String, new_name: String) -> (bool, String, String) {
    py.allow_threads(|| file_manager::fm_rename_folder_impl(&folder_path, &new_name))
}

#[pyfunction]
fn fm_move_folders(
    py: Python<'_>,
    folder_paths: Vec<String>,
    dest_dir: String,
) -> Vec<(String, String, bool, String)> {
    py.allow_threads(|| file_manager::fm_move_folders_impl(&folder_paths, &dest_dir))
}

#[pyfunction]
fn fm_list_media_recursive(py: Python<'_>, root_dir: String) -> Vec<(String, bool, u64, f64)> {
    py.allow_threads(|| file_manager::fm_list_media_recursive_impl(&root_dir))
}

#[pyfunction]
fn hyperglass_available() -> bool {
    hyperglass::available()
}

#[pyfunction]
fn hyperglass_attach(hwnd: isize, dark: bool) -> bool {
    hyperglass::attach(hwnd, dark)
}

#[pyfunction]
fn hyperglass_detach(hwnd: isize) {
    hyperglass::detach(hwnd);
}

#[pyfunction]
fn hyperglass_set_dark(hwnd: isize, dark: bool) {
    hyperglass::set_dark(hwnd, dark);
}

#[pyfunction]
fn hyperglass_set_look(frost: f32, tint: f32, refraction: f32, saturation: f32) {
    hyperglass::set_look(frost, tint, refraction, saturation);
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
fn hyperglass_set_lens(
    hwnd: isize,
    slot: u8,
    key: u64,
    x: f32,
    y: f32,
    w: f32,
    h: f32,
    clip_x: f32,
    clip_y: f32,
    clip_w: f32,
    clip_h: f32,
    radius: f32,
    animate: bool,
) {
    hyperglass::set_lens(
        hwnd, slot, key, x, y, w, h, clip_x, clip_y, clip_w, clip_h, radius, animate,
    );
}

#[pyfunction]
fn hyperglass_clear_lens(hwnd: isize, slot: u8, fade: bool) {
    hyperglass::clear_lens(hwnd, slot, fade);
}

#[pyfunction]
fn hyperglass_state(hwnd: isize) -> String {
    hyperglass::state(hwnd)
}

#[pyfunction]
fn hyperglass_capture_mode() -> String {
    hyperglass::capture_mode()
}

#[pyfunction]
fn hyperglass_backdrop_luma(hwnd: isize) -> Option<f32> {
    hyperglass::backdrop_luma(hwnd)
}

#[pyfunction]
fn hyperglass_shown(hwnd: isize) {
    hyperglass::shown(hwnd);
}

#[pyfunction]
fn hyperglass_set_borderless(hwnd: isize, enabled: bool) -> bool {
    hyperglass::set_borderless(hwnd, enabled)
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
    m.add_function(wrap_pyfunction!(fm_list_drives, m)?)?;
    m.add_function(wrap_pyfunction!(fm_list_dir, m)?)?;
    m.add_function(wrap_pyfunction!(fm_folder_stats, m)?)?;
    m.add_function(wrap_pyfunction!(fm_find_dups_against, m)?)?;
    m.add_function(wrap_pyfunction!(fm_folder_previews, m)?)?;
    m.add_function(wrap_pyfunction!(fm_create_folder, m)?)?;
    m.add_function(wrap_pyfunction!(fm_move_files, m)?)?;
    m.add_function(wrap_pyfunction!(fm_rename_folder, m)?)?;
    m.add_function(wrap_pyfunction!(fm_move_folders, m)?)?;
    m.add_function(wrap_pyfunction!(fm_list_media_recursive, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_available, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_attach, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_detach, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_set_dark, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_set_look, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_set_lens, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_clear_lens, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_state, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_capture_mode, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_backdrop_luma, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_shown, m)?)?;
    m.add_function(wrap_pyfunction!(hyperglass_set_borderless, m)?)?;
    Ok(())
}
