//! Subfase 6.3 + P2: pares pHash exactos por bandas disjuntas (principio del
//! palomar) + POPCNT paralelo (`rayon`) y ordenación determinista por similitud
//! coseno con producto punto vectorizable y paralelo.

use std::collections::HashMap;

use rayon::prelude::*;

#[inline]
fn emit_cross(
    out: &mut Vec<(i64, i64, u32)>,
    g_a: &[(usize, i64)],
    g_b: &[(usize, i64)],
    dist: u32,
) {
    for &(idx_a, id_a) in g_a {
        for &(idx_b, id_b) in g_b {
            if idx_a < idx_b {
                out.push((id_a, id_b, dist));
            } else {
                out.push((id_b, id_a, dist));
            }
        }
    }
}

/// Encuentra todos los pares `(id_a, id_b, distancia)` con Hamming <= `max_dist`.
///
/// Algoritmo 100 % exacto (cero falsos negativos) con paridad bit-a-bit con Python:
/// 1) Agrupación previa de hashes idénticos (emite `d = 0` en O(N));
/// 2) Partición de 64 bits en `(max_dist + 1)` bandas disjuntas (principio del
///    palomar) paralelizada por banda con `rayon` para `1 <= max_dist <= 7`;
/// 3) POPCNT paralelo sobre hashes únicos para umbrales altos o conjuntos pequeños.
pub fn find_phash_pairs_impl(items: &[(i64, u64)], max_dist: u32) -> Vec<(i64, i64, u32)> {
    let n = items.len();
    if n < 2 {
        return Vec::new();
    }

    // 1) Agrupar hashes idénticos primero
    let mut by_hash: HashMap<u64, Vec<(usize, i64)>> = HashMap::with_capacity(n);
    for (idx, &(fid, h)) in items.iter().enumerate() {
        by_hash.entry(h).or_default().push((idx, fid));
    }

    let mut pairs: Vec<(i64, i64, u32)> = Vec::new();
    for g in by_hash.values() {
        let m = g.len();
        if m >= 2 {
            for i in 0..m {
                let id_a = g[i].1;
                for j in (i + 1)..m {
                    pairs.push((id_a, g[j].1, 0));
                }
            }
        }
    }

    if max_dist == 0 || by_hash.len() < 2 {
        pairs.sort_unstable_by_key(|&(a, b, _)| (a, b));
        return pairs;
    }

    let unicos: Vec<(u64, Vec<(usize, i64)>)> = by_hash.into_iter().collect();
    let u_len = unicos.len();

    // 2) Bandas disjuntas por principio del palomar (exacto para 1 <= max_dist <= 7)
    if max_dist <= 7 && u_len >= 64 {
        let n_bands = (max_dist as usize) + 1;
        let base_w = 64usize / n_bands;
        let extra = 64usize % n_bands;
        let mut shifts = Vec::with_capacity(n_bands);
        let mut masks = Vec::with_capacity(n_bands);
        let mut pos = 0usize;
        for b in 0..n_bands {
            let w = base_w + usize::from(b < extra);
            shifts.push(pos);
            let mask = if w >= 64 { u64::MAX } else { (1u64 << w) - 1 };
            masks.push(mask);
            pos += w;
        }

        let band_pairs: Vec<Vec<(i64, i64, u32)>> = (0..n_bands)
            .into_par_iter()
            .map(|b| {
                let sh = shifts[b];
                let mk = masks[b];
                let mut buckets: HashMap<u64, Vec<usize>> = HashMap::new();
                for (u_idx, (hv, _)) in unicos.iter().enumerate() {
                    let key = (*hv >> sh) & mk;
                    buckets.entry(key).or_default().push(u_idx);
                }
                let mut local = Vec::new();
                for c in buckets.values() {
                    let lc = c.len();
                    if lc < 2 {
                        continue;
                    }
                    for i in 0..lc {
                        let u = c[i];
                        let hu = unicos[u].0;
                        for j in (i + 1)..lc {
                            let v = c[j];
                            let xor = hu ^ unicos[v].0;
                            let d = xor.count_ones();
                            if d <= max_dist {
                                // Emitir solo en la primera banda coincidente (dedup sin tabla)
                                let mut dup = false;
                                for k in 0..b {
                                    if ((xor >> shifts[k]) & masks[k]) == 0 {
                                        dup = true;
                                        break;
                                    }
                                }
                                if !dup {
                                    emit_cross(&mut local, &unicos[u].1, &unicos[v].1, d);
                                }
                            }
                        }
                    }
                }
                local
            })
            .collect();

        for mut part in band_pairs {
            pairs.append(&mut part);
        }
        pairs.sort_unstable_by_key(|&(a, b, _)| (a, b));
        return pairs;
    }

    // 3) Fallback POPCNT paralelo para conjuntos pequeños o umbrales altos (>= 8)
    let extra_pairs: Vec<(i64, i64, u32)> = (0..u_len)
        .into_par_iter()
        .flat_map_iter(|i| {
            let (h_a, ref g_a) = unicos[i];
            let mut local = Vec::new();
            for j in (i + 1)..u_len {
                let (h_b, ref g_b) = unicos[j];
                let d = (h_a ^ h_b).count_ones();
                if d <= max_dist {
                    emit_cross(&mut local, g_a, g_b, d);
                }
            }
            local
        })
        .collect();
    pairs.extend(extra_pairs);
    pairs.sort_unstable_by_key(|&(a, b, _)| (a, b));
    pairs
}

#[inline]
fn dot_f32(a: &[f32], b: &[f32]) -> f32 {
    let mut s0 = 0.0f32;
    let mut s1 = 0.0f32;
    let mut s2 = 0.0f32;
    let mut s3 = 0.0f32;
    let mut a_it = a.chunks_exact(4);
    let mut b_it = b.chunks_exact(4);
    for (ca, cb) in (&mut a_it).zip(&mut b_it) {
        s0 += ca[0] * cb[0];
        s1 += ca[1] * cb[1];
        s2 += ca[2] * cb[2];
        s3 += ca[3] * cb[3];
    }
    let mut rem = 0.0f32;
    for (&x, &y) in a_it.remainder().iter().zip(b_it.remainder().iter()) {
        rem += x * y;
    }
    (s0 + s1) + (s2 + s3) + rem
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
            let inv = 1.0f32 / norm;
            for &v in slice {
                normed.push(v * inv);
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

    const PAR_THRESHOLD: usize = 4096;

    for _ in 1..m {
        let cur_vec = &normed[cur * dim..(cur + 1) * dim];
        let best_j = if m >= PAR_THRESHOLD {
            // Búsqueda paralela determinista: en empate exacto gana el índice menor
            let (_best_sim, best_idx) = (0..m)
                .into_par_iter()
                .fold(
                    || (-2.0f32, usize::MAX),
                    |(bs, bi), j| {
                        if used[j] {
                            return (bs, bi);
                        }
                        let dot = dot_f32(cur_vec, &normed[j * dim..(j + 1) * dim]);
                        if dot > bs || (dot == bs && j < bi) {
                            (dot, j)
                        } else {
                            (bs, bi)
                        }
                    },
                )
                .reduce(
                    || (-2.0f32, usize::MAX),
                    |(s1, i1), (s2, i2)| {
                        if s1 > s2 || (s1 == s2 && i1 < i2) {
                            (s1, i1)
                        } else {
                            (s2, i2)
                        }
                    },
                );
            best_idx
        } else {
            let mut best_j = 0usize;
            let mut best_sim = -2.0f32;
            for j in 0..m {
                if used[j] {
                    continue;
                }
                let dot = dot_f32(cur_vec, &normed[j * dim..(j + 1) * dim]);
                if dot > best_sim {
                    best_sim = dot;
                    best_j = j;
                }
            }
            best_j
        };
        if best_j >= m {
            break;
        }
        used[best_j] = true;
        order.push(ids[valid_idx[best_j]]);
        cur = best_j;
    }

    order.extend(invalid_ids);
    order
}
