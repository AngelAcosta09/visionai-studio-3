//! Subfase 6.3: pares pHash con POPCNT paralelo (rayon) y ordenación determinista
//! por similitud coseno (DINOv2 / CLIP).

use rayon::prelude::*;

/// Encuentra todos los pares (id_a, id_b, distancia) con Hamming <= max_dist.
pub fn find_phash_pairs_impl(items: &[(i64, u64)], max_dist: u32) -> Vec<(i64, i64, u32)> {
    let n = items.len();
    if n < 2 {
        return Vec::new();
    }
    let mut pairs: Vec<(i64, i64, u32)> = (0..n)
        .into_par_iter()
        .flat_map_iter(|i| {
            let (id_a, h_a) = items[i];
            let mut local = Vec::new();
            for j in (i + 1)..n {
                let (id_b, h_b) = items[j];
                let d = (h_a ^ h_b).count_ones();
                if d <= max_dist {
                    local.push((id_a, id_b, d));
                }
            }
            local
        })
        .collect();
    pairs.sort_unstable_by_key(|&(a, b, _)| (a, b));
    pairs
}

/// Ordena `ids` de forma determinista por vecino más cercano en coseno.
/// `flat_embeddings` tiene longitud `ids.len() * dim`.
pub fn order_by_similarity_impl(
    ids: &[i64],
    flat_embeddings: &[f32],
    dim: usize,
) -> Vec<i64> {
    let n = ids.len();
    if n <= 2 || dim == 0 || flat_embeddings.len() != n * dim {
        return ids.to_vec();
    }

    // Normalizar L2 cada vector; los vectores nulos quedan al final en su orden original.
    let mut valid_idx: Vec<usize> = Vec::with_capacity(n);
    let mut invalid_ids: Vec<i64> = Vec::new();
    let mut normed: Vec<f32> = Vec::with_capacity(n * dim);

    for i in 0..n {
        let slice = &flat_embeddings[i * dim..(i + 1) * dim];
        let norm_sq: f32 = slice.iter().map(|v| v * v).sum();
        let norm = norm_sq.sqrt();
        if norm > 1e-12 && norm.is_finite() {
            valid_idx.push(i);
            for v in slice {
                normed.push(v / norm);
            }
        } else {
            invalid_ids.push(ids[i]);
        }
    }

    let m = valid_idx.len();
    if m <= 2 {
        let mut out: Vec<i64> = valid_idx.into_iter().map(|i| ids[i]).collect();
        out.extend(invalid_ids);
        return out;
    }

    let mut used = vec![false; m];
    let mut order: Vec<i64> = Vec::with_capacity(n);
    let mut cur = 0usize;
    used[0] = true;
    order.push(ids[valid_idx[0]]);

    for _ in 1..m {
        let cur_vec = &normed[cur * dim..(cur + 1) * dim];
        let mut best_j = 0usize;
        let mut best_sim = -2.0f32;
        for j in 0..m {
            if used[j] {
                continue;
            }
            let cand = &normed[j * dim..(j + 1) * dim];
            let mut dot = 0.0f32;
            for k in 0..dim {
                dot += cur_vec[k] * cand[k];
            }
            if dot > best_sim {
                best_sim = dot;
                best_j = j;
            }
        }
        used[best_j] = true;
        order.push(ids[valid_idx[best_j]]);
        cur = best_j;
    }

    order.extend(invalid_ids);
    order
}
