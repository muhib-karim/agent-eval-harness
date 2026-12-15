//! High-performance Rust accelerator for `agent-eval-harness`.
//!
//! Provides:
//! - Exact cancellation-free Stirling log-gamma + symmetric-product unbiased `pass@k`
//! - CPython MT19937-compatible bootstrap CIs (Rayon batch) and Acklam Wilson score intervals
//! - Rayon-parallel JSONL evidence streaming, strict validation, and end-to-end aggregation
//! - Zero-allocation streaming SHA-256 chain verification & parallel task-manifest hashing
//! - Canonical Myers unified-diff hashing

use rayon::prelude::*;
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashMap, HashSet};
use std::fs::File;
use std::io::{BufRead, BufReader, Read};

const DIRECT_PRODUCT_THRESHOLD: u64 = 256;
const PARALLEL_BATCH_THRESHOLD: usize = 2048;
const UNCATEGORIZED: &str = "uncategorized";

// ---------------------------------------------------------------------------
// Exact log-gamma & unbiased pass@k combinatorics
// ---------------------------------------------------------------------------

/// Stirling remainder R(z) = ln(Gamma(z)) - (z - 0.5)*ln(z) + z - 0.5*ln(2*pi).
/// Exact to full IEEE-754 f64 precision for z >= 12.0; uses recurrence for smaller z.
#[inline]
pub fn stirling_remainder(mut z: f64) -> f64 {
    let mut shift = 0.0_f64;
    let orig = z;
    while z < 12.0 {
        shift -= z.ln();
        z += 1.0;
    }
    let inv = 1.0 / z;
    let inv2 = inv * inv;
    let asymp = inv
        * (1.0 / 12.0
            + inv2
                * (-1.0 / 360.0
                    + inv2
                        * (1.0 / 1260.0
                            + inv2 * (-1.0 / 1680.0 + inv2 * (1.0 / 1188.0)))));
    if shift == 0.0 {
        asymp
    } else {
        let ln_g_z = (z - 0.5) * z.ln() - z + asymp;
        let ln_g_orig = ln_g_z + shift;
        ln_g_orig - (orig - 0.5) * orig.ln() + orig
    }
}

/// Cancellation-free log(C(n-c, k) / C(n, k)) via algebraic cancellation of linear/log terms.
#[inline]
pub fn log_comb_ratio(n: u64, c: u64, k: u64) -> f64 {
    let nf = n as f64;
    let cf = c as f64;
    let kf = k as f64;
    let a = nf - cf + 1.0;
    let b = nf - kf + 1.0;
    let c_den = nf + 1.0;
    let d = nf - cf - kf + 1.0;
    let log_part = (a - 0.5) * (-cf / c_den).ln_1p()
        + (b - 0.5) * (-kf / c_den).ln_1p()
        - (d - 0.5) * (-(cf + kf) / c_den).ln_1p();
    let rem_part = stirling_remainder(a) + stirling_remainder(b)
        - stirling_remainder(c_den)
        - stirling_remainder(d);
    log_part + rem_part
}

/// Unbiased pass@k estimator: 1 - C(n - c, k) / C(n, k).
pub fn pass_at_k_core(n: i64, c: i64, k: i64) -> Result<f64, String> {
    if n <= 0 || c < 0 || c > n || k <= 0 || k > n {
        return Err("require 0 <= c <= n and 1 <= k <= n".to_string());
    }
    let (nu, cu, ku) = (n as u64, c as u64, k as u64);
    if ku == 1 {
        return Ok(cu as f64 / nu as f64);
    }
    if cu == 0 {
        return Ok(0.0);
    }
    if nu - cu < ku {
        return Ok(1.0);
    }
    let nf = nu as f64;
    let log_fail = if cu.min(ku) <= DIRECT_PRODUCT_THRESHOLD {
        let (steps, num) = if ku <= cu {
            (ku, cu as f64)
        } else {
            (cu, ku as f64)
        };
        let mut sum = 0.0_f64;
        let mut comp = 0.0_f64;
        for i in 0..steps {
            let term = (-num / (nf - i as f64)).ln_1p();
            let t = sum + term;
            if sum.abs() >= term.abs() {
                comp += (sum - t) + term;
            } else {
                comp += (term - t) + sum;
            }
            sum = t;
        }
        sum + comp
    } else {
        log_comb_ratio(nu, cu, ku)
    };
    Ok((-log_fail.exp_m1()).clamp(0.0, 1.0))
}

pub fn pass_at_k_batch_core(triples: &[(i64, i64, i64)]) -> Result<Vec<f64>, String> {
    if triples.len() >= PARALLEL_BATCH_THRESHOLD {
        triples
            .par_iter()
            .map(|&(n, c, k)| pass_at_k_core(n, c, k))
            .collect()
    } else {
        triples
            .iter()
            .map(|&(n, c, k)| pass_at_k_core(n, c, k))
            .collect()
    }
}

// ---------------------------------------------------------------------------
// CPython-compatible MT19937 PRNG + Bootstrap CI + Wilson CI
// ---------------------------------------------------------------------------

struct PyMt19937 {
    mt: [u32; 624],
    index: usize,
}

impl PyMt19937 {
    fn from_seed(seed: i128) -> Self {
        let mut abs_val = seed.unsigned_abs();
        let mut key: Vec<u32> = Vec::new();
        if abs_val == 0 {
            key.push(0);
        } else {
            while abs_val > 0 {
                key.push((abs_val & 0xffff_ffff) as u32);
                abs_val >>= 32;
            }
        }
        let mut mt = [0u32; 624];
        mt[0] = 19_650_218u32;
        for mti in 1..624 {
            let prev = mt[mti - 1];
            mt[mti] = 1_812_433_253u32
                .wrapping_mul(prev ^ (prev >> 30))
                .wrapping_add(mti as u32);
        }
        let mut i: usize = 1;
        let mut j: usize = 0;
        let mut k: usize = 624.max(key.len());
        while k > 0 {
            let prev = mt[i - 1];
            mt[i] = (mt[i] ^ ((prev ^ (prev >> 30)).wrapping_mul(1_664_525u32)))
                .wrapping_add(key[j])
                .wrapping_add(j as u32);
            i += 1;
            j += 1;
            if i >= 624 {
                mt[0] = mt[623];
                i = 1;
            }
            if j >= key.len() {
                j = 0;
            }
            k -= 1;
        }
        for _ in 0..623 {
            let prev = mt[i - 1];
            mt[i] = (mt[i] ^ ((prev ^ (prev >> 30)).wrapping_mul(1_566_083_941u32)))
                .wrapping_sub(i as u32);
            i += 1;
            if i >= 624 {
                mt[0] = mt[623];
                i = 1;
            }
        }
        mt[0] = 0x8000_0000u32;
        Self { mt, index: 624 }
    }

    #[inline]
    fn twist(&mut self) {
        const MATRIX_A: u32 = 0x9908_b0df;
        const UPPER_MASK: u32 = 0x8000_0000;
        const LOWER_MASK: u32 = 0x7fff_ffff;
        for kk in 0..227 {
            let y = (self.mt[kk] & UPPER_MASK) | (self.mt[kk + 1] & LOWER_MASK);
            self.mt[kk] = self.mt[kk + 397] ^ (y >> 1) ^ if y & 1 != 0 { MATRIX_A } else { 0 };
        }
        for kk in 227..623 {
            let y = (self.mt[kk] & UPPER_MASK) | (self.mt[kk + 1] & LOWER_MASK);
            self.mt[kk] = self.mt[kk - 227] ^ (y >> 1) ^ if y & 1 != 0 { MATRIX_A } else { 0 };
        }
        let y = (self.mt[623] & UPPER_MASK) | (self.mt[0] & LOWER_MASK);
        self.mt[623] = self.mt[396] ^ (y >> 1) ^ if y & 1 != 0 { MATRIX_A } else { 0 };
        self.index = 0;
    }

    #[inline]
    fn next_u32(&mut self) -> u32 {
        if self.index >= 624 {
            self.twist();
        }
        let mut y = self.mt[self.index];
        self.index += 1;
        y ^= y >> 11;
        y ^= (y << 7) & 0x9d2c_5680;
        y ^= (y << 15) & 0xefc6_0000;
        y ^= y >> 18;
        y
    }

    #[inline]
    fn next_f64(&mut self) -> f64 {
        let a = (self.next_u32() >> 5) as f64;
        let b = (self.next_u32() >> 6) as f64;
        (a * 67_108_864.0 + b) * (1.0 / 9_007_199_254_740_992.0)
    }
}

#[inline]
pub fn percentile_sorted(sorted_values: &[f64], q: f64) -> Result<f64, String> {
    if sorted_values.is_empty() {
        return Err("need at least one value".to_string());
    }
    if !(0.0..=1.0).contains(&q) {
        return Err("q must be between 0 and 1".to_string());
    }
    let last = sorted_values.len() - 1;
    let position = q * (last as f64);
    let low = position as usize;
    let high = (low + 1).min(last);
    Ok(sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low as f64))
}

pub fn bootstrap_mean_ci_core(
    values: &[f64],
    seed: i128,
    resamples: i64,
    confidence: f64,
) -> Result<(f64, f64), String> {
    if resamples < 1 {
        return Err("resamples must be positive".to_string());
    }
    if !(confidence > 0.0 && confidence < 1.0) {
        return Err("confidence must be between 0 and 1".to_string());
    }
    if values.is_empty() {
        return Err("need at least one value".to_string());
    }
    let first = values[0];
    if values.iter().all(|&v| v == first) {
        return Ok((first, first));
    }
    let resamples_u = resamples as usize;
    let mut rng = PyMt19937::from_seed(seed);
    let n = values.len();
    let nf = n as f64;
    let mut means = Vec::with_capacity(resamples_u);
    for _ in 0..resamples_u {
        let mut sum = 0.0_f64;
        let mut comp = 0.0_f64;
        for _ in 0..n {
            let idx = ((rng.next_f64() * nf) as usize).min(n - 1);
            let x = values[idx];
            let t = sum + x;
            if sum.abs() >= x.abs() {
                comp += (sum - t) + x;
            } else {
                comp += (x - t) + sum;
            }
            sum = t;
        }
        means.push((sum + comp) / nf);
    }
    means.sort_by(|a, b| a.total_cmp(b));
    let tail = (1.0 - confidence) / 2.0;
    let lo = percentile_sorted(&means, tail)?;
    let hi = percentile_sorted(&means, 1.0 - tail)?;
    Ok((lo, hi))
}

pub fn bootstrap_mean_ci_batch_core(
    series: &[Vec<f64>],
    seed: i128,
    resamples: i64,
    confidence: f64,
) -> Result<Vec<(f64, f64)>, String> {
    if resamples < 1 {
        return Err("resamples must be positive".to_string());
    }
    if !(confidence > 0.0 && confidence < 1.0) {
        return Err("confidence must be between 0 and 1".to_string());
    }
    series
        .par_iter()
        .map(|vals| bootstrap_mean_ci_core(vals, seed, resamples, confidence))
        .collect()
}

/// Acklam rational approximation to inverse standard normal CDF (error < 1.15e-9).
pub fn norm_ppf(p: f64) -> Result<f64, String> {
    if !(p > 0.0 && p < 1.0) {
        return Err("probability must be strictly between 0 and 1".to_string());
    }
    const A: [f64; 6] = [
        -3.969_683_028_665_376e1,
        2.209_460_984_245_205e2,
        -2.759_285_104_469_687e2,
        1.383_577_518_672_69e2,
        -3.066_479_806_614_716e1,
        2.506_628_277_459_239,
    ];
    const B: [f64; 5] = [
        -5.447_609_879_822_406e1,
        1.615_858_368_580_409e2,
        -1.556_989_798_598_866e2,
        6.680_131_188_771_972e1,
        -1.328_068_155_288_572e1,
    ];
    const C: [f64; 6] = [
        -7.784_894_002_430_293e-3,
        -3.223_964_580_411_365e-1,
        -2.400_758_277_161_838,
        -2.549_732_539_343_734,
        4.374_664_141_464_968,
        2.938_163_982_698_783,
    ];
    const D: [f64; 4] = [
        7.784_695_709_041_462e-3,
        3.224_671_290_700_398e-1,
        2.445_134_137_142_996,
        3.754_408_661_907_416,
    ];
    const P_LOW: f64 = 0.02425;
    const P_HIGH: f64 = 1.0 - P_LOW;

    if p < P_LOW {
        let q = (-2.0 * p.ln()).sqrt();
        Ok((((((C[0] * q + C[1]) * q + C[2]) * q + C[3]) * q + C[4]) * q + C[5])
            / ((((D[0] * q + D[1]) * q + D[2]) * q + D[3]) * q + 1.0))
    } else if p <= P_HIGH {
        let q = p - 0.5;
        let r = q * q;
        Ok((((((A[0] * r + A[1]) * r + A[2]) * r + A[3]) * r + A[4]) * r + A[5]) * q
            / (((((B[0] * r + B[1]) * r + B[2]) * r + B[3]) * r + B[4]) * r + 1.0))
    } else {
        let q = (-2.0 * (1.0 - p).ln()).sqrt();
        Ok(-(((((C[0] * q + C[1]) * q + C[2]) * q + C[3]) * q + C[4]) * q + C[5])
            / ((((D[0] * q + D[1]) * q + D[2]) * q + D[3]) * q + 1.0))
    }
}

#[inline]
fn wilson_with_z(passed: i64, total: i64, z: f64, z2: f64) -> Result<(f64, f64), String> {
    if total < 1 || passed < 0 || passed > total {
        return Err("require 0 <= passed <= total and total >= 1".to_string());
    }
    let n = total as f64;
    let p = passed as f64 / n;
    let denom = 1.0 + z2 / n;
    let center = p + z2 / (2.0 * n);
    let margin = z * ((p * (1.0 - p) / n) + z2 / (4.0 * n * n)).sqrt();
    let lo = if passed == 0 {
        0.0
    } else {
        ((center - margin) / denom).clamp(0.0, 1.0)
    };
    let hi = if passed == total {
        1.0
    } else {
        ((center + margin) / denom).clamp(0.0, 1.0)
    };
    Ok((lo, hi))
}

pub fn wilson_ci_core(passed: i64, total: i64, confidence: f64) -> Result<(f64, f64), String> {
    if !(confidence > 0.0 && confidence < 1.0) {
        return Err("confidence must be between 0 and 1".to_string());
    }
    let z = norm_ppf(0.5 + confidence / 2.0)?;
    wilson_with_z(passed, total, z, z * z)
}

pub fn wilson_ci_batch_core(
    pairs: &[(i64, i64)],
    confidence: f64,
) -> Result<Vec<(f64, f64)>, String> {
    if !(confidence > 0.0 && confidence < 1.0) {
        return Err("confidence must be between 0 and 1".to_string());
    }
    let z = norm_ppf(0.5 + confidence / 2.0)?;
    let z2 = z * z;
    if pairs.len() >= PARALLEL_BATCH_THRESHOLD {
        pairs
            .par_iter()
            .map(|&(p, t)| wilson_with_z(p, t, z, z2))
            .collect()
    } else {
        pairs
            .iter()
            .map(|&(p, t)| wilson_with_z(p, t, z, z2))
            .collect()
    }
}

// ---------------------------------------------------------------------------
// Rayon-parallel JSONL evidence streaming, strict validation & aggregation
// ---------------------------------------------------------------------------

fn default_schema_version() -> String {
    "1.0".to_string()
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RawIsolationRecord {
    pub requested: String,
    pub used: String,
    #[serde(default)]
    pub warning: Option<String>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RawAttempt {
    #[serde(default = "default_schema_version")]
    pub schema_version: String,
    pub attempt_id: String,
    pub model: String,
    pub runner: String,
    pub task_id: String,
    pub repeat: u64,
    pub outcome: String,
    #[serde(default)]
    pub tests_passed: u64,
    #[serde(default)]
    pub tests_total: u64,
    pub wall_time_s: f64,
    pub generation_time_s: f64,
    pub grading_time_s: f64,
    #[serde(default)]
    pub input_tokens: Option<u64>,
    #[serde(default)]
    pub output_tokens: Option<u64>,
    #[serde(default)]
    pub cost_usd: Option<f64>,
    #[serde(default)]
    pub error: Option<String>,
    pub artifacts: String,
    #[serde(default)]
    pub category: Option<String>,
    #[serde(default)]
    pub isolation: Option<RawIsolationRecord>,
    #[serde(default)]
    pub retries: u64,
    #[serde(default)]
    pub retry_reasons: Vec<String>,
}

fn validate_attempt(row: &RawAttempt) -> bool {
    if row.schema_version != "1.0" || row.repeat < 1 {
        return false;
    }
    if !matches!(row.outcome.as_str(), "pass" | "fail" | "error" | "timeout") {
        return false;
    }
    if row.tests_passed > row.tests_total {
        return false;
    }
    if !(row.wall_time_s >= 0.0 && row.wall_time_s.is_finite())
        || !(row.generation_time_s >= 0.0 && row.generation_time_s.is_finite())
        || !(row.grading_time_s >= 0.0 && row.grading_time_s.is_finite())
    {
        return false;
    }
    if let Some(cost) = row.cost_usd {
        if !(cost >= 0.0 && cost.is_finite()) {
            return false;
        }
    }
    if row.retries != row.retry_reasons.len() as u64 {
        return false;
    }
    if let Some(iso) = &row.isolation {
        if !matches!(iso.requested.as_str(), "local" | "docker")
            || !matches!(iso.used.as_str(), "local" | "docker")
        {
            return false;
        }
    }
    true
}

pub fn parse_attempts_jsonl_str(content: &str) -> Result<Vec<RawAttempt>, String> {
    let numbered: Vec<(usize, &str)> = content
        .lines()
        .enumerate()
        .filter_map(|(idx, line)| {
            let trimmed = line.trim();
            if trimmed.is_empty() {
                None
            } else {
                Some((idx + 1, trimmed))
            }
        })
        .collect();

    if numbered.is_empty() {
        return Err("results contain no attempts".to_string());
    }

    let parsed: Vec<(usize, Result<RawAttempt, String>)> = numbered
        .par_iter()
        .map(|&(line_no, line)| {
            let res = serde_json::from_str::<RawAttempt>(line)
                .map_err(|_| format!("invalid attempt on line {line_no}"))
                .and_then(|row| {
                    if validate_attempt(&row) {
                        Ok(row)
                    } else {
                        Err(format!("invalid attempt on line {line_no}"))
                    }
                });
            (line_no, res)
        })
        .collect();

    let mut attempts = Vec::with_capacity(parsed.len());
    let mut seen_ids: HashSet<String> = HashSet::with_capacity(parsed.len());
    let mut seen_keys: HashSet<(String, String, u64)> = HashSet::with_capacity(parsed.len());

    for (line_no, item) in parsed {
        let attempt = item?;
        if !seen_ids.insert(attempt.attempt_id.clone()) {
            return Err(format!("duplicate attempt id on line {line_no}"));
        }
        let key = (
            attempt.model.clone(),
            attempt.task_id.clone(),
            attempt.repeat,
        );
        if !seen_keys.insert(key) {
            return Err(format!("duplicate model/task/repeat on line {line_no}"));
        }
        attempts.push(attempt);
    }

    Ok(attempts)
}

#[derive(Debug)]
pub struct ModelAggregate {
    pub model: String,
    pub attempts: usize,
    pub passed: usize,
    pub outcomes: [usize; 4], // pass, fail, error, timeout
    pub mean_wall_time_s: f64,
    pub median_wall_time_s: f64,
    pub wall_times_s: Vec<f64>,
    pub input_tokens: Option<u64>,
    pub output_tokens: Option<u64>,
    pub cost_usd: Option<f64>,
    pub input_tokens_reported: usize,
    pub output_tokens_reported: usize,
    pub cost_reported: usize,
    pub retries: u64,
    pub isolation: Vec<(String, String, usize)>,
    pub tasks: Vec<(String, usize, usize)>, // (task_id, attempts, passed)
}

#[derive(Debug)]
pub struct JsonlAggregate {
    pub total_attempts: usize,
    pub task_categories: BTreeMap<String, String>,
    pub models: Vec<ModelAggregate>,
}

/// Stream, strictly validate, deduplicate, and aggregate a `results.jsonl` payload end-to-end
/// in Rust without crossing FFI per attempt.
pub fn aggregate_jsonl_str(content: &str) -> Result<JsonlAggregate, String> {
    let attempts = parse_attempts_jsonl_str(content)?;
    let total_attempts = attempts.len();

    let mut task_categories: BTreeMap<String, String> = BTreeMap::new();
    let mut grouped: BTreeMap<String, Vec<usize>> = BTreeMap::new();
    for (idx, row) in attempts.iter().enumerate() {
        let cat = row.category.as_deref().unwrap_or(UNCATEGORIZED);
        match task_categories.get(&row.task_id) {
            Some(existing) if existing != cat => {
                return Err(format!("task {} has conflicting categories", row.task_id));
            }
            None => {
                task_categories.insert(row.task_id.clone(), cat.to_string());
            }
            _ => {}
        }
        grouped.entry(row.model.clone()).or_default().push(idx);
    }

    let grouped_vec: Vec<(String, Vec<usize>)> = grouped.into_iter().collect();
    let models: Vec<ModelAggregate> = grouped_vec
        .into_par_iter()
        .map(|(model, indices)| {
            let mut task_counts: BTreeMap<&str, (usize, usize)> = BTreeMap::new();
            let mut outcomes = [0usize; 4];
            let mut wall_times_s = Vec::with_capacity(indices.len());
            let mut wall_sum = 0.0_f64;
            let mut wall_comp = 0.0_f64;
            let mut in_sum = 0u64;
            let mut in_rep = 0usize;
            let mut out_sum = 0u64;
            let mut out_rep = 0usize;
            let mut cost_sum = 0.0_f64;
            let mut cost_rep = 0usize;
            let mut retries = 0u64;
            let mut iso_counts: BTreeMap<(&str, &str), usize> = BTreeMap::new();
            let mut passed_total = 0usize;

            for idx in &indices {
                let row = &attempts[*idx];
                let is_pass = row.outcome == "pass";
                if is_pass {
                    outcomes[0] += 1;
                    passed_total += 1;
                } else if row.outcome == "fail" {
                    outcomes[1] += 1;
                } else if row.outcome == "error" {
                    outcomes[2] += 1;
                } else {
                    outcomes[3] += 1;
                }
                let entry = task_counts.entry(row.task_id.as_str()).or_insert((0, 0));
                entry.0 += 1;
                if is_pass {
                    entry.1 += 1;
                }
                let wt = row.wall_time_s;
                wall_times_s.push(wt);
                let t = wall_sum + wt;
                if wall_sum.abs() >= wt.abs() {
                    wall_comp += (wall_sum - t) + wt;
                } else {
                    wall_comp += (wt - t) + wall_sum;
                }
                wall_sum = t;

                if let Some(v) = row.input_tokens {
                    in_sum += v;
                    in_rep += 1;
                }
                if let Some(v) = row.output_tokens {
                    out_sum += v;
                    out_rep += 1;
                }
                if let Some(v) = row.cost_usd {
                    cost_sum += v;
                    cost_rep += 1;
                }
                retries += row.retries;
                if let Some(iso) = &row.isolation {
                    *iso_counts
                        .entry((iso.requested.as_str(), iso.used.as_str()))
                        .or_insert(0) += 1;
                }
            }

            let mean_wall_time_s = (wall_sum + wall_comp) / (wall_times_s.len() as f64);
            let mut sorted_times = wall_times_s.clone();
            sorted_times.sort_by(|a, b| a.total_cmp(b));
            let mid = sorted_times.len() / 2;
            let median_wall_time_s = if sorted_times.len() % 2 == 1 {
                sorted_times[mid]
            } else {
                0.5 * (sorted_times[mid - 1] + sorted_times[mid])
            };

            ModelAggregate {
                model,
                attempts: indices.len(),
                passed: passed_total,
                outcomes,
                mean_wall_time_s,
                median_wall_time_s,
                wall_times_s,
                input_tokens: if in_rep > 0 { Some(in_sum) } else { None },
                output_tokens: if out_rep > 0 { Some(out_sum) } else { None },
                cost_usd: if cost_rep > 0 { Some(cost_sum) } else { None },
                input_tokens_reported: in_rep,
                output_tokens_reported: out_rep,
                cost_reported: cost_rep,
                retries,
                isolation: iso_counts
                    .into_iter()
                    .map(|((req, used), cnt)| (req.to_string(), used.to_string(), cnt))
                    .collect(),
                tasks: task_counts
                    .into_iter()
                    .map(|(tid, (att, pas))| (tid.to_string(), att, pas))
                    .collect(),
            }
        })
        .collect();

    Ok(JsonlAggregate {
        total_attempts,
        task_categories,
        models,
    })
}

// ---------------------------------------------------------------------------
// Zero-allocation streaming SHA-256 evidence chain & parallel file hashing
// ---------------------------------------------------------------------------

#[inline]
fn trim_ascii_bytes(mut s: &[u8]) -> &[u8] {
    while let Some(&first) = s.first() {
        if first.is_ascii_whitespace() {
            s = &s[1..];
        } else {
            break;
        }
    }
    while let Some(&last) = s.last() {
        if last.is_ascii_whitespace() {
            s = &s[..s.len() - 1];
        } else {
            break;
        }
    }
    s
}

pub fn compute_evidence_chain_core(path: &str) -> Result<(usize, String), String> {
    let file = File::open(path).map_err(|e| format!("cannot open {path}: {e}"))?;
    let mut reader = BufReader::with_capacity(256 * 1024, file);
    let mut count = 0usize;
    let mut prev_hex = [b'0'; 64];
    let mut line_buf: Vec<u8> = Vec::with_capacity(1024);
    let mut hasher = Sha256::new();
    loop {
        line_buf.clear();
        let n = reader
            .read_until(b'\n', &mut line_buf)
            .map_err(|e| format!("read error: {e}"))?;
        if n == 0 {
            break;
        }
        let trimmed = trim_ascii_bytes(&line_buf);
        if trimmed.is_empty() {
            continue;
        }
        hasher.update(prev_hex);
        hasher.update(b"\n");
        hasher.update(trimmed);
        let digest = hasher.finalize_reset();
        hex::encode_to_slice(digest, &mut prev_hex).map_err(|e| e.to_string())?;
        count += 1;
    }
    let head = String::from_utf8(prev_hex.to_vec()).map_err(|e| e.to_string())?;
    Ok((count, head))
}

pub fn hash_file_streaming(path: &str) -> Result<String, String> {
    let mut file = File::open(path).map_err(|e| format!("cannot open {path}: {e}"))?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 65_536];
    loop {
        let n = file.read(&mut buf).map_err(|e| format!("read error: {e}"))?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(hex::encode(hasher.finalize()))
}

pub fn hash_files_parallel_core(paths: &[String]) -> Result<HashMap<String, String>, String> {
    let pairs: Result<Vec<(String, String)>, String> = paths
        .par_iter()
        .map(|p| hash_file_streaming(p).map(|h| (p.clone(), h)))
        .collect();
    Ok(pairs?.into_iter().collect())
}

// ---------------------------------------------------------------------------
// Canonical Myers line diff & SHA-256 unified-diff fingerprint
// ---------------------------------------------------------------------------

#[inline]
fn fnv1a_64(s: &str) -> u64 {
    let mut h: u64 = 0xcbf2_9ce4_8422_2325;
    for b in s.as_bytes() {
        h ^= u64::from(*b);
        h = h.wrapping_mul(0x0000_0100_0000_01b3);
    }
    h
}

/// Deterministic Myers shortest-edit-script diff with prefix/suffix trimming.
/// Returns `(sha256_hex, added, removed, unchanged)`.
pub fn unified_diff_hash_core(old_text: &str, new_text: &str) -> (String, usize, usize, usize) {
    let old_lines: Vec<&str> = old_text.lines().collect();
    let new_lines: Vec<&str> = new_text.lines().collect();

    let mut prefix = 0usize;
    let min_len = old_lines.len().min(new_lines.len());
    while prefix < min_len && old_lines[prefix] == new_lines[prefix] {
        prefix += 1;
    }

    let mut suffix = 0usize;
    while suffix < (min_len - prefix)
        && old_lines[old_lines.len() - 1 - suffix] == new_lines[new_lines.len() - 1 - suffix]
    {
        suffix += 1;
    }

    let a = &old_lines[prefix..old_lines.len() - suffix];
    let b = &new_lines[prefix..new_lines.len() - suffix];
    let n = a.len();
    let m = b.len();

    let mut hasher = Sha256::new();
    for line in &old_lines[..prefix] {
        hasher.update(b"=");
        hasher.update(line.as_bytes());
        hasher.update(b"\n");
    }

    let mut added = 0usize;
    let mut removed = 0usize;
    let mut unchanged = prefix + suffix;

    if n == 0 {
        for line in b {
            hasher.update(b"+");
            hasher.update(line.as_bytes());
            hasher.update(b"\n");
        }
        added = m;
    } else if m == 0 {
        for line in a {
            hasher.update(b"-");
            hasher.update(line.as_bytes());
            hasher.update(b"\n");
        }
        removed = n;
    } else {
        let a_hash: Vec<u64> = a.iter().map(|s| fnv1a_64(s)).collect();
        let b_hash: Vec<u64> = b.iter().map(|s| fnv1a_64(s)).collect();
        let max_d = n + m;
        let offset = max_d as isize;
        let mut v = vec![0isize; 2 * max_d + 1];
        let mut trace: Vec<Vec<isize>> = Vec::new();
        let mut final_d = max_d;

        'outer: for d in 0..=max_d {
            trace.push(v.clone());
            let di = d as isize;
            let mut k = -di;
            while k <= di {
                let idx = (k + offset) as usize;
                let mut x = if k == -di || (k != di && v[idx - 1] < v[idx + 1]) {
                    v[idx + 1]
                } else {
                    v[idx - 1] + 1
                };
                let mut y = x - k;
                while (x as usize) < n
                    && (y as usize) < m
                    && a_hash[x as usize] == b_hash[y as usize]
                    && a[x as usize] == b[y as usize]
                {
                    x += 1;
                    y += 1;
                }
                v[idx] = x;
                if (x as usize) >= n && (y as usize) >= m {
                    final_d = d;
                    break 'outer;
                }
                k += 2;
            }
        }

        let mut ops: Vec<(u8, usize)> = Vec::with_capacity(n + m);
        let mut x = n as isize;
        let mut y = m as isize;
        for d in (1..=final_d).rev() {
            let v_prev = &trace[d];
            let k = x - y;
            let di = d as isize;
            let idx = (k + offset) as usize;
            let prev_k = if k == -di || (k != di && v_prev[idx - 1] < v_prev[idx + 1]) {
                k + 1
            } else {
                k - 1
            };
            let prev_x = v_prev[(prev_k + offset) as usize];
            let prev_y = prev_x - prev_k;

            while x > prev_x && y > prev_y {
                x -= 1;
                y -= 1;
                ops.push((0, x as usize));
            }
            if x == prev_x {
                y -= 1;
                ops.push((1, y as usize));
            } else {
                x -= 1;
                ops.push((2, x as usize));
            }
        }
        while x > 0 && y > 0 {
            x -= 1;
            y -= 1;
            ops.push((0, x as usize));
        }

        for &(op, idx) in ops.iter().rev() {
            match op {
                0 => {
                    hasher.update(b"=");
                    hasher.update(a[idx].as_bytes());
                    hasher.update(b"\n");
                    unchanged += 1;
                }
                1 => {
                    hasher.update(b"+");
                    hasher.update(b[idx].as_bytes());
                    hasher.update(b"\n");
                    added += 1;
                }
                _ => {
                    hasher.update(b"-");
                    hasher.update(a[idx].as_bytes());
                    hasher.update(b"\n");
                    removed += 1;
                }
            }
        }
    }

    for line in &old_lines[old_lines.len() - suffix..] {
        hasher.update(b"=");
        hasher.update(line.as_bytes());
        hasher.update(b"\n");
    }

    (hex::encode(hasher.finalize()), added, removed, unchanged)
}

// ---------------------------------------------------------------------------
// PyO3 bindings (compiled when `python` feature is enabled)
// ---------------------------------------------------------------------------

#[cfg(feature = "python")]
mod pybindings {
    use super::*;
    use pyo3::exceptions::PyValueError;
    use pyo3::prelude::*;

    type ModelAggHead = (
        String,
        usize,
        usize,
        (usize, usize, usize, usize),
        f64,
        f64,
        Vec<f64>,
    );
    type ModelAggTail = (
        Option<u64>,
        Option<u64>,
        Option<f64>,
        usize,
        usize,
        usize,
        u64,
        Vec<(String, String, usize)>,
        Vec<(String, usize, usize)>,
    );
    type ModelAggTuple = (ModelAggHead, ModelAggTail);
    type JsonlAggTuple = (usize, Vec<(String, String)>, Vec<ModelAggTuple>);

    fn to_py_err(msg: String) -> PyErr {
        PyValueError::new_err(msg)
    }

    #[pyfunction]
    fn pass_at_k(n: i64, c: i64, k: i64) -> PyResult<f64> {
        pass_at_k_core(n, c, k).map_err(to_py_err)
    }

    #[pyfunction]
    fn pass_at_k_batch(py: Python<'_>, triples: Vec<(i64, i64, i64)>) -> PyResult<Vec<f64>> {
        py.allow_threads(|| pass_at_k_batch_core(&triples))
            .map_err(to_py_err)
    }

    #[pyfunction]
    fn bootstrap_mean_ci(
        py: Python<'_>,
        values: Vec<f64>,
        seed: i128,
        resamples: i64,
        confidence: f64,
    ) -> PyResult<(f64, f64)> {
        py.allow_threads(|| bootstrap_mean_ci_core(&values, seed, resamples, confidence))
            .map_err(to_py_err)
    }

    #[pyfunction]
    fn bootstrap_mean_ci_batch(
        py: Python<'_>,
        series: Vec<Vec<f64>>,
        seed: i128,
        resamples: i64,
        confidence: f64,
    ) -> PyResult<Vec<(f64, f64)>> {
        py.allow_threads(|| bootstrap_mean_ci_batch_core(&series, seed, resamples, confidence))
            .map_err(to_py_err)
    }

    #[pyfunction]
    fn wilson_ci(passed: i64, total: i64, confidence: f64) -> PyResult<(f64, f64)> {
        wilson_ci_core(passed, total, confidence).map_err(to_py_err)
    }

    #[pyfunction]
    fn wilson_ci_batch(
        py: Python<'_>,
        pairs: Vec<(i64, i64)>,
        confidence: f64,
    ) -> PyResult<Vec<(f64, f64)>> {
        py.allow_threads(|| wilson_ci_batch_core(&pairs, confidence))
            .map_err(to_py_err)
    }

    #[pyfunction]
    fn validate_jsonl_file(py: Python<'_>, path: String) -> PyResult<usize> {
        let content = std::fs::read_to_string(&path)?;
        let rows = py
            .allow_threads(|| parse_attempts_jsonl_str(&content))
            .map_err(to_py_err)?;
        Ok(rows.len())
    }

    #[pyfunction]
    fn aggregate_jsonl_file(py: Python<'_>, path: String) -> PyResult<JsonlAggTuple> {
        let content = std::fs::read_to_string(&path)?;
        let agg = py
            .allow_threads(|| aggregate_jsonl_str(&content))
            .map_err(to_py_err)?;
        let cats: Vec<(String, String)> = agg.task_categories.into_iter().collect();
        let models: Vec<ModelAggTuple> = agg
            .models
            .into_iter()
            .map(|m| {
                (
                    (
                        m.model,
                        m.attempts,
                        m.passed,
                        (m.outcomes[0], m.outcomes[1], m.outcomes[2], m.outcomes[3]),
                        m.mean_wall_time_s,
                        m.median_wall_time_s,
                        m.wall_times_s,
                    ),
                    (
                        m.input_tokens,
                        m.output_tokens,
                        m.cost_usd,
                        m.input_tokens_reported,
                        m.output_tokens_reported,
                        m.cost_reported,
                        m.retries,
                        m.isolation,
                        m.tasks,
                    ),
                )
            })
            .collect();
        Ok((agg.total_attempts, cats, models))
    }

    #[pyfunction]
    fn compute_evidence_chain(py: Python<'_>, path: String) -> PyResult<(usize, String)> {
        py.allow_threads(|| compute_evidence_chain_core(&path))
            .map_err(to_py_err)
    }

    #[pyfunction]
    fn hash_files_parallel(
        py: Python<'_>,
        paths: Vec<String>,
    ) -> PyResult<HashMap<String, String>> {
        py.allow_threads(|| hash_files_parallel_core(&paths))
            .map_err(to_py_err)
    }

    #[pyfunction]
    fn unified_diff_hash(
        py: Python<'_>,
        old_text: String,
        new_text: String,
    ) -> (String, usize, usize, usize) {
        py.allow_threads(|| unified_diff_hash_core(&old_text, &new_text))
    }

    #[pymodule]
    fn eval_fast(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_function(wrap_pyfunction!(pass_at_k, m)?)?;
        m.add_function(wrap_pyfunction!(pass_at_k_batch, m)?)?;
        m.add_function(wrap_pyfunction!(bootstrap_mean_ci, m)?)?;
        m.add_function(wrap_pyfunction!(bootstrap_mean_ci_batch, m)?)?;
        m.add_function(wrap_pyfunction!(wilson_ci, m)?)?;
        m.add_function(wrap_pyfunction!(wilson_ci_batch, m)?)?;
        m.add_function(wrap_pyfunction!(validate_jsonl_file, m)?)?;
        m.add_function(wrap_pyfunction!(aggregate_jsonl_file, m)?)?;
        m.add_function(wrap_pyfunction!(compute_evidence_chain, m)?)?;
        m.add_function(wrap_pyfunction!(hash_files_parallel, m)?)?;
        m.add_function(wrap_pyfunction!(unified_diff_hash, m)?)?;
        Ok(())
    }
}

// ---------------------------------------------------------------------------
// Pure-Rust unit tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_pass_at_k_exact_small_and_large() {
        assert_eq!(pass_at_k_core(3, 1, 1).unwrap(), 1.0 / 3.0);
        assert_eq!(pass_at_k_core(10, 0, 5).unwrap(), 0.0);
        assert_eq!(pass_at_k_core(10, 6, 5).unwrap(), 1.0);
        assert!((pass_at_k_core(4, 2, 2).unwrap() - 5.0 / 6.0).abs() < 1e-12);
        let lg = pass_at_k_core(100_000, 500, 500).unwrap();
        assert!(lg > 0.91 && lg < 0.93, "got {lg}");
        let p256 = pass_at_k_core(10_000, 256, 256).unwrap();
        let p257 = pass_at_k_core(10_000, 257, 257).unwrap();
        assert!(p257 > p256 && (p257 - p256) < 0.02);
        assert!(pass_at_k_core(0, 0, 1).is_err());
        assert!(pass_at_k_core(5, -1, 1).is_err());
        assert!(pass_at_k_core(5, 6, 1).is_err());
        assert!(pass_at_k_core(5, 1, 0).is_err());
        assert!(pass_at_k_core(5, 1, 6).is_err());
    }

    #[test]
    fn test_bootstrap_mt19937_determinism_and_degenerate() {
        let vals = [0.0, 1.0, 1.0, 0.5, 1.0 / 3.0, 0.0, 1.0];
        let a = bootstrap_mean_ci_core(&vals, 20261021, 500, 0.95).unwrap();
        let b = bootstrap_mean_ci_core(&vals, 20261021, 500, 0.95).unwrap();
        assert_eq!(a, b);
        assert!(a.0 <= a.1 && a.0 >= 0.0 && a.1 <= 1.0);
        assert_eq!(
            bootstrap_mean_ci_core(&[1.0 / 3.0, 1.0 / 3.0], 7, 100, 0.95).unwrap(),
            (1.0 / 3.0, 1.0 / 3.0)
        );
        assert!(bootstrap_mean_ci_core(&[], 7, 100, 0.95).is_err());
        assert!(bootstrap_mean_ci_core(&[1.0], 7, 0, 0.95).is_err());
        assert!(bootstrap_mean_ci_core(&[1.0], 7, 10, 1.0).is_err());
    }

    #[test]
    fn test_wilson_ci_bounds() {
        let (lo, hi) = wilson_ci_core(50, 100, 0.95).unwrap();
        assert!((lo - 0.403_83).abs() < 1e-4, "lo={lo}");
        assert!((hi - 0.596_17).abs() < 1e-4, "hi={hi}");
        let (lo0, hi0) = wilson_ci_core(0, 20, 0.999).unwrap();
        assert_eq!(lo0, 0.0);
        assert!(hi0 > 0.3 && hi0 < 0.6);
        let (lo1, hi1) = wilson_ci_core(20, 20, 0.999).unwrap();
        assert!(lo1 > 0.4 && lo1 < 0.7);
        assert_eq!(hi1, 1.0);
        assert!(wilson_ci_core(-1, 10, 0.95).is_err());
        assert!(wilson_ci_core(11, 10, 0.95).is_err());
        assert!(wilson_ci_core(0, 0, 0.95).is_err());
    }

    #[test]
    fn test_parse_and_aggregate_jsonl() {
        let r1 = r#"{"schema_version":"1.0","attempt_id":"a1","model":"m","runner":"mock","task_id":"t1","repeat":1,"outcome":"pass","tests_passed":3,"tests_total":3,"wall_time_s":1.0,"generation_time_s":0.6,"grading_time_s":0.4,"artifacts":"attempts/a1","category":"alg"}"#;
        let r2 = r#"{"schema_version":"1.0","attempt_id":"a2","model":"m","runner":"mock","task_id":"t1","repeat":2,"outcome":"fail","tests_passed":1,"tests_total":3,"wall_time_s":3.0,"generation_time_s":2.0,"grading_time_s":1.0,"artifacts":"attempts/a2","category":"alg"}"#;
        let agg = aggregate_jsonl_str(&format!("{r1}\n\n{r2}\n")).unwrap();
        assert_eq!(agg.total_attempts, 2);
        assert_eq!(agg.models.len(), 1);
        assert_eq!(agg.models[0].passed, 1);
        assert_eq!(agg.models[0].mean_wall_time_s, 2.0);
        assert_eq!(agg.models[0].median_wall_time_s, 2.0);
        assert!(parse_attempts_jsonl_str("").is_err());
        let dup = format!("{r1}\n{r1}\n");
        assert!(parse_attempts_jsonl_str(&dup)
            .unwrap_err()
            .contains("duplicate attempt id on line 2"));
        let bad_schema = r1.replace("\"1.0\"", "\"2.0\"");
        assert!(parse_attempts_jsonl_str(&bad_schema)
            .unwrap_err()
            .contains("line 1"));
    }

    #[test]
    fn test_unified_diff_hash_and_counts() {
        let old = "a\nb\nc\nd\n";
        let new = "a\nx\nc\ny\nz\n";
        let (h1, added, removed, unchanged) = unified_diff_hash_core(old, new);
        assert_eq!(h1.len(), 64);
        assert_eq!((added, removed, unchanged), (3, 2, 2));
        let (h_same, a2, r2, u2) = unified_diff_hash_core(old, old);
        assert_eq!((a2, r2, u2), (0, 0, 4));
        assert_ne!(h1, h_same);
    }

    #[test]
    fn test_evidence_chain_and_parallel_hashing() {
        let tmp = std::env::temp_dir().join("eval_fast_unit_chain.jsonl");
        std::fs::write(&tmp, "{\"a\":1}\n\n{\"a\":2}\n").unwrap();
        let p = tmp.to_string_lossy().to_string();
        let (cnt, head1) = compute_evidence_chain_core(&p).unwrap();
        assert_eq!(cnt, 2);
        assert_eq!(head1.len(), 64);
        let hashes = hash_files_parallel_core(std::slice::from_ref(&p)).unwrap();
        assert_eq!(hashes[&p].len(), 64);
        std::fs::write(&tmp, "{\"a\":1}\n{\"a\":3}\n").unwrap();
        let (_, head2) = compute_evidence_chain_core(&p).unwrap();
        assert_ne!(head1, head2);
        let _ = std::fs::remove_file(&tmp);
    }
}
