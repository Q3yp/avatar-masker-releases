//! Pure-Rust (ort 2.0 ONNX Runtime) cross-platform CPU inference and privacy redaction core
//! for YOLOX-Tiny @ 640x640.
//!
//! Platform-independent: designed to be shared cleanly across desktop (`masker-gui`),
//! CLI tools, and future mobile targets.

use std::path::Path;
use std::sync::{Mutex, OnceLock};
use std::time::Instant;

use anyhow::{anyhow, Result};
use image::{imageops, DynamicImage, Rgba, RgbaImage};
use ort::environment::Environment;
use ort::session::builder::GraphOptimizationLevel;
use ort::session::Session;
use ort::value::Tensor;
use serde::{Deserialize, Serialize};

static ORT_ENV: OnceLock<Environment> = OnceLock::new();

fn ort_env() -> Result<&'static Environment> {
    if let Some(env) = ORT_ENV.get() {
        return Ok(env);
    }
    let env = ort::init()
        .with_name("avatar-masker")
        .build()
        .map_err(|e| anyhow!("Failed to initialize ONNX Runtime environment: {e}"))?;
    let _ = ORT_ENV.set(env);
    Ok(ORT_ENV.get().expect("ORT_ENV initialized"))
}

pub const INPUT_SIZE: usize = 640;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum MaskClass {
    Avatar,
    Username,
    Manual,
}

impl MaskClass {
    pub fn label_zh(self) -> &'static str {
        match self {
            MaskClass::Avatar => "头像",
            MaskClass::Username => "用户名",
            MaskClass::Manual => "手动",
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MaskBox {
    pub id: u64,
    pub cls: MaskClass,
    /// [x1, y1, x2, y2] in original image pixel coordinates.
    pub rect: [f32; 4],
    pub score: f32,
    pub enabled: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum RedactMode {
    Mosaic,
    ColorBlock,
    Frosted,
    Blur,
    Solid,
}

fn default_mosaic_gray() -> f32 {
    0.78
}

fn default_color_block_grid() -> u32 {
    2
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MaskStyle {
    pub mode: RedactMode,
    /// Mosaic cell size in pixels (6..32).
    pub mosaic_size: u32,
    /// Mosaic output grayscale desaturation ratio (0.0 = original color, 1.0 = full grayscale).
    #[serde(default = "default_mosaic_gray")]
    pub mosaic_gray: f32,
    /// Adaptive original-color block grid divisions along the box's shorter side (2..=4, default 2x2).
    #[serde(default = "default_color_block_grid")]
    pub color_block_grid: u32,
    /// Gaussian blur sigma (4.0..28.0).
    pub blur_sigma: f32,
    /// Solid fill RGBA color.
    pub solid_color: [u8; 4],
    /// Relative box expansion ratio (e.g. 0.06 = +6% each side).
    pub pad_ratio: f32,
    pub mask_avatar: bool,
    pub mask_username: bool,
}

impl Default for MaskStyle {
    fn default() -> Self {
        Self {
            mode: RedactMode::Mosaic,
            mosaic_size: 24,
            mosaic_gray: default_mosaic_gray(),
            color_block_grid: default_color_block_grid(),
            blur_sigma: 10.0,
            solid_color: [24, 24, 28, 255],
            pad_ratio: 0.06,
            mask_avatar: true,
            mask_username: true,
        }
    }
}

#[derive(Debug, Clone)]
pub struct DetectConfig {
    /// Minimum score kept in the detection list (low so UI threshold slider filters instantaneously).
    pub min_store_conf: f32,
    pub iou_threshold: f32,
    pub slice_tall: bool,
}

impl Default for DetectConfig {
    fn default() -> Self {
        Self {
            min_store_conf: 0.15,
            iou_threshold: 0.45,
            slice_tall: true,
        }
    }
}

pub struct MaskerEngine {
    session: Mutex<Session>,
    input_name: String,
}

impl MaskerEngine {
    pub fn from_file(path: impl AsRef<Path>) -> Result<Self> {
        let p = path.as_ref();
        let env = ort_env()?;
        let threads = std::thread::available_parallelism()
            .map(|n| n.get().min(6))
            .unwrap_or(4);
        let session = Session::builder(env)
            .map_err(|e| anyhow!("{e}"))?
            .with_optimization_level(GraphOptimizationLevel::Level3)
            .map_err(|e| anyhow!("{e}"))?
            .with_intra_threads(threads)
            .map_err(|e| anyhow!("{e}"))?
            .commit_from_file(p)
            .map_err(|e| anyhow!("Failed to load ONNX model {}: {e}", p.display()))?;
        let input_name = session
            .inputs()
            .first()
            .map(|i| i.name().to_string())
            .unwrap_or_else(|| "images".to_string());
        Ok(Self {
            session: Mutex::new(session),
            input_name,
        })
    }

    pub fn from_bytes(bytes: &[u8]) -> Result<Self> {
        let env = ort_env()?;
        let threads = std::thread::available_parallelism()
            .map(|n| n.get().min(6))
            .unwrap_or(4);
        let session = Session::builder(env)
            .map_err(|e| anyhow!("{e}"))?
            .with_optimization_level(GraphOptimizationLevel::Level3)
            .map_err(|e| anyhow!("{e}"))?
            .with_intra_threads(threads)
            .map_err(|e| anyhow!("{e}"))?
            .commit_from_memory(bytes)
            .map_err(|e| anyhow!("Failed to load ONNX model from memory: {e}"))?;
        let input_name = session
            .inputs()
            .first()
            .map(|i| i.name().to_string())
            .unwrap_or_else(|| "images".to_string());
        Ok(Self {
            session: Mutex::new(session),
            input_name,
        })
    }

    /// Detect avatars & usernames on any screenshot using adaptive 2D tiling for
    /// wide high-resolution desktop screenshots and tall mobile long screenshots.
    /// Returns `(boxes, elapsed_ms)`.
    pub fn detect(&self, img: &DynamicImage, cfg: &DetectConfig) -> Result<(Vec<MaskBox>, f32)> {
        let t0 = Instant::now();
        let rgb = img.to_rgb8();
        let (w, h) = rgb.dimensions();

        let raw_dets = if !cfg.slice_tall {
            self.predict_tile(&rgb, cfg.min_store_conf, cfg.iou_threshold)?
        } else {
            let plan = build_tile_plan(w, h);
            if plan.tiles.is_empty() {
                self.predict_tile(&rgb, cfg.min_store_conf, cfg.iou_threshold)?
            } else {
                let mut all: Vec<(MaskBox, bool)> = Vec::new();
                if plan.include_global {
                    for d in self.predict_tile(&rgb, cfg.min_store_conf, cfg.iou_threshold)? {
                        all.push((d, false));
                    }
                }
                for (x0, y0, tw, th) in plan.tiles {
                    let sub = imageops::crop_imm(&rgb, x0, y0, tw, th).to_image();
                    let tile_dets =
                        self.predict_tile(&sub, cfg.min_store_conf, cfg.iou_threshold)?;
                    const SEAM_EPS: f32 = 6.0;
                    for mut d in tile_dets {
                        let touches_internal_seam =
                            (x0 > 0 && d.rect[0] <= SEAM_EPS)
                                || (y0 > 0 && d.rect[1] <= SEAM_EPS)
                                || (x0 + tw < w && d.rect[2] >= (tw as f32) - SEAM_EPS)
                                || (y0 + th < h && d.rect[3] >= (th as f32) - SEAM_EPS);
                        d.rect[0] += x0 as f32;
                        d.rect[1] += y0 as f32;
                        d.rect[2] += x0 as f32;
                        d.rect[3] += y0 as f32;
                        all.push((d, touches_internal_seam));
                    }
                }
                wbf_merge_with_seam(all, cfg.iou_threshold)
            }
        };

        let boxes = raw_dets
            .into_iter()
            .enumerate()
            .map(|(idx, mut b)| {
                b.id = (idx as u64) + 1;
                b.rect[0] = b.rect[0].clamp(0.0, w as f32);
                b.rect[1] = b.rect[1].clamp(0.0, h as f32);
                b.rect[2] = b.rect[2].clamp(0.0, w as f32);
                b.rect[3] = b.rect[3].clamp(0.0, h as f32);
                b
            })
            .collect();

        Ok((boxes, t0.elapsed().as_secs_f32() * 1000.0))
    }

    fn predict_tile(
        &self,
        rgb: &image::RgbImage,
        conf_thr: f32,
        iou_thr: f32,
    ) -> Result<Vec<MaskBox>> {
        let (w, h) = rgb.dimensions();
        let ratio = (INPUT_SIZE as f32 / h as f32).min(INPUT_SIZE as f32 / w as f32);
        let nw = ((w as f32) * ratio).round().max(1.0) as u32;
        let nh = ((h as f32) * ratio).round().max(1.0) as u32;
        let resized = imageops::resize(rgb, nw, nh, imageops::FilterType::Triangle);

        // YOLOX expects BGR float32 NCHW unnormalized [0..255], padded with 114
        let plane = INPUT_SIZE * INPUT_SIZE;
        let mut buf = vec![114.0f32; 3 * plane];
        let raw_px = resized.as_raw();
        let nw_usize = nw as usize;
        let nh_usize = nh as usize;
        for y in 0..nh_usize {
            let dst_row = y * INPUT_SIZE;
            let src_row = y * nw_usize * 3;
            for x in 0..nw_usize {
                let s = src_row + x * 3;
                let d = dst_row + x;
                buf[d] = raw_px[s + 2] as f32;             // B
                buf[plane + d] = raw_px[s + 1] as f32;     // G
                buf[2 * plane + d] = raw_px[s] as f32;     // R
            }
        }

        let input_tensor = Tensor::from_array(([1usize, 3, INPUT_SIZE, INPUT_SIZE], buf))?;
        let mut session = self.session.lock().expect("ONNX session mutex poisoned");
        let outputs = session.run(ort::inputs![self.input_name.as_str() => input_tensor])?;
        let (shape, data) = outputs[0].try_extract_tensor::<f32>()?;
        let n_preds = shape[1] as usize;
        let stride = shape[2] as usize; // 5 + num_classes (= 7)

        let mut cands = Vec::new();
        for i in 0..n_preds {
            let base = i * stride;
            let obj = data[base + 4];
            if obj < conf_thr {
                continue;
            }
            let p_av = data[base + 5];
            let p_un = data[base + 6];
            let (cls, cls_p) = if p_av >= p_un {
                (MaskClass::Avatar, p_av)
            } else {
                (MaskClass::Username, p_un)
            };
            let score = obj * cls_p;
            if score < conf_thr {
                continue;
            }

            let cx = data[base];
            let cy = data[base + 1];
            let bw = data[base + 2];
            let bh = data[base + 3];
            let x1 = (cx - bw * 0.5) / ratio;
            let y1 = (cy - bh * 0.5) / ratio;
            let x2 = (cx + bw * 0.5) / ratio;
            let y2 = (cy + bh * 0.5) / ratio;
            if x2 > x1 + 2.0 && y2 > y1 + 2.0 {
                cands.push(MaskBox {
                    id: 0,
                    cls,
                    rect: [x1, y1, x2, y2],
                    score,
                    enabled: true,
                });
            }
        }

        Ok(merge_nms(cands, iou_thr))
    }
}

struct TilePlan {
    include_global: bool,
    /// `(x0, y0, width, height)` in original image pixels.
    tiles: Vec<(u32, u32, u32, u32)>,
}

/// Partition an axis of length `len` into `n` evenly spaced overlapping intervals.
fn axis_intervals(len: u32, n: u32, overlap_ratio: f32) -> Vec<(u32, u32)> {
    if n <= 1 {
        return vec![(0, len)];
    }
    // Solve: n * span - (n - 1) * overlap = len, where overlap = overlap_ratio * span
    let denom = (n as f32) - ((n - 1) as f32) * overlap_ratio;
    let span = ((len as f32) / denom).ceil().clamp(INPUT_SIZE as f32, len as f32) as u32;
    let max_start = len.saturating_sub(span);
    let mut out = Vec::with_capacity(n as usize);
    for i in 0..n {
        let start = if i + 1 == n {
            max_start
        } else {
            (((max_start as f32) * (i as f32)) / ((n - 1) as f32)).round() as u32
        };
        out.push((start, span.min(len - start)));
    }
    out
}

/// Adaptive 2D tiling strategy:
/// - Standard screenshots (`<= 1280` on both axes and aspect ratio `<= 2.2`): single global pass.
/// - High-res / wide desktop screenshots (`w > 1280` or `h > 1280`): global pass + overlapping 2D grid
///   so small 12-14px usernames stay well above YOLOX stride-8 resolution.
/// - Ultra-tall mobile long screenshots (`h > w * 2.2`): vertical overlapping strip tiles.
fn build_tile_plan(w: u32, h: u32) -> TilePlan {
    const SINGLE_PASS_LIMIT: u32 = 1280;
    const TARGET_TILE_SPAN: f32 = 1150.0;
    const OVERLAP_RATIO: f32 = 0.18;

    let is_ultra_tall = h > (w as f32 * 2.2) as u32;
    let needs_grid = w > SINGLE_PASS_LIMIT || h > SINGLE_PASS_LIMIT || is_ultra_tall;
    if !needs_grid {
        return TilePlan {
            include_global: true,
            tiles: Vec::new(),
        };
    }

    let nx = if w > SINGLE_PASS_LIMIT {
        ((w as f32 / TARGET_TILE_SPAN).ceil() as u32).clamp(2, 4)
    } else {
        1
    };

    let ny = if is_ultra_tall && w <= SINGLE_PASS_LIMIT {
        let strip_h = ((w as f32) * 1.65).clamp(INPUT_SIZE as f32, TARGET_TILE_SPAN);
        let denom = strip_h * (1.0 - OVERLAP_RATIO);
        (((h as f32 - strip_h * OVERLAP_RATIO) / denom).ceil() as u32).clamp(2, 12)
    } else if h > SINGLE_PASS_LIMIT {
        ((h as f32 / TARGET_TILE_SPAN).ceil() as u32).clamp(2, 6)
    } else {
        1
    };

    let xs = axis_intervals(w, nx, OVERLAP_RATIO);
    let ys = axis_intervals(h, ny, OVERLAP_RATIO);
    let mut tiles = Vec::with_capacity(xs.len() * ys.len());
    for &(y0, th) in &ys {
        for &(x0, tw) in &xs {
            tiles.push((x0, y0, tw, th));
        }
    }

    // Include a global pass unless the screenshot is an ultra-tall strip where global scale collapses
    let include_global = !is_ultra_tall || h <= (w as f32 * 2.5) as u32;
    TilePlan {
        include_global,
        tiles,
    }
}

fn box_iou_and_ios(a: &[f32; 4], b: &[f32; 4]) -> (f32, f32) {
    let xx1 = a[0].max(b[0]);
    let yy1 = a[1].max(b[1]);
    let xx2 = a[2].min(b[2]);
    let yy2 = a[3].min(b[3]);
    let inter = (xx2 - xx1).max(0.0) * (yy2 - yy1).max(0.0);
    let area_a = (a[2] - a[0]).max(0.0) * (a[3] - a[1]).max(0.0);
    let area_b = (b[2] - b[0]).max(0.0) * (b[3] - b[1]).max(0.0);
    let iou = inter / (area_a + area_b - inter + 1e-6);
    let ios = inter / (area_a.min(area_b) + 1e-6);
    (iou, ios)
}

/// Weighted Box Fusion (WBF) with internal tile-seam truncation filtering:
/// - Full interior boxes are fused first using score^2-weighted coordinates across overlapping
///   predictions (`iou >= iou_thr`), eliminating single-anchor boundary jitter without hard NMS bias.
/// - Partial/contained fragments (`ios > 0.75`) are absorbed without shrinking the full box.
/// - Detections physically truncated by an internal tile cut seam (`seam_clipped = true`) are
///   suppressed whenever an interior detection already covers them (`iou > 0.20 || ios > 0.40`).
fn wbf_merge_with_seam(boxes: Vec<(MaskBox, bool)>, iou_thr: f32) -> Vec<MaskBox> {
    let mut kept = Vec::new();
    for target_cls in [MaskClass::Avatar, MaskClass::Username] {
        let mut cls_boxes: Vec<(MaskBox, bool)> = boxes
            .iter()
            .filter(|(b, _)| b.cls == target_cls)
            .cloned()
            .collect();

        // Prioritize non-seam-clipped detections, then highest confidence score
        cls_boxes.sort_by(|(a, a_seam), (b, b_seam)| {
            a_seam
                .cmp(b_seam)
                .then_with(|| b.score.total_cmp(&a.score))
        });

        let mut used = vec![false; cls_boxes.len()];
        for i in 0..cls_boxes.len() {
            if used[i] {
                continue;
            }
            let (ref seed, seed_seam) = cls_boxes[i];
            used[i] = true;

            let mut w_sum = seed.score * seed.score;
            let mut acc = [
                seed.rect[0] * w_sum,
                seed.rect[1] * w_sum,
                seed.rect[2] * w_sum,
                seed.rect[3] * w_sum,
            ];
            let mut best_score = seed.score;

            for j in (i + 1)..cls_boxes.len() {
                if used[j] {
                    continue;
                }
                let (ref cand, cand_seam) = cls_boxes[j];
                let cur_rect = [
                    acc[0] / w_sum,
                    acc[1] / w_sum,
                    acc[2] / w_sum,
                    acc[3] / w_sum,
                ];
                let (iou, ios) = box_iou_and_ios(&cur_rect, &cand.rect);

                if !seed_seam && cand_seam {
                    // Drop any box truncated by an internal tile seam that overlaps this full box
                    if iou > 0.20 || ios > 0.40 {
                        used[j] = true;
                    }
                    continue;
                }

                if iou >= iou_thr {
                    // Strong mutual match: fuse into consensus weighted average
                    used[j] = true;
                    if cand.score >= best_score * 0.55 {
                        let w = cand.score * cand.score;
                        for k in 0..4 {
                            acc[k] += cand.rect[k] * w;
                        }
                        w_sum += w;
                    }
                    if cand.score > best_score {
                        best_score = cand.score;
                    }
                } else if ios > 0.78 {
                    // Contained fragment: suppress without shrinking the full box
                    used[j] = true;
                }
            }

            let mut fused = seed.clone();
            fused.score = best_score;
            fused.rect = [
                acc[0] / w_sum,
                acc[1] / w_sum,
                acc[2] / w_sum,
                acc[3] / w_sum,
            ];
            kept.push(fused);
        }
    }
    kept
}

fn merge_nms(boxes: Vec<MaskBox>, iou_thr: f32) -> Vec<MaskBox> {
    wbf_merge_with_seam(boxes.into_iter().map(|b| (b, false)).collect(), iou_thr)
}

/// Render mosaic / Gaussian blur / solid redaction onto a cloned RGBA image.
pub fn apply_masks(
    src: &RgbaImage,
    boxes: &[MaskBox],
    conf_threshold: f32,
    style: &MaskStyle,
) -> RgbaImage {
    let mut out = src.clone();
    let (img_w, img_h) = out.dimensions();

    for b in boxes {
        if !b.enabled {
            continue;
        }
        match b.cls {
            MaskClass::Avatar => {
                if !style.mask_avatar || b.score < conf_threshold {
                    continue;
                }
            }
            MaskClass::Username => {
                if !style.mask_username || b.score < conf_threshold {
                    continue;
                }
            }
            MaskClass::Manual => {}
        }

        let bw = (b.rect[2] - b.rect[0]).max(1.0);
        let bh = (b.rect[3] - b.rect[1]).max(1.0);
        let px = bw * style.pad_ratio;
        let py = bh * style.pad_ratio;

        let x1 = (b.rect[0] - px).floor().clamp(0.0, img_w.saturating_sub(1) as f32) as u32;
        let y1 = (b.rect[1] - py).floor().clamp(0.0, img_h.saturating_sub(1) as f32) as u32;
        let x2 = (b.rect[2] + px).ceil().clamp(0.0, img_w as f32) as u32;
        let y2 = (b.rect[3] + py).ceil().clamp(0.0, img_h as f32) as u32;
        if x2 <= x1 + 1 || y2 <= y1 + 1 {
            continue;
        }
        let rw = x2 - x1;
        let rh = y2 - y1;

        match style.mode {
            RedactMode::Solid => {
                let px_col = Rgba(style.solid_color);
                for y in y1..y2 {
                    for x in x1..x2 {
                        out.put_pixel(x, y, px_col);
                    }
                }
            }
            RedactMode::Mosaic => {
                let cell = style.mosaic_size.max(4);
                let gr = style.mosaic_gray.clamp(0.0, 1.0);
                let mut by = y1;
                while by < y2 {
                    let by2 = (by + cell).min(y2);
                    let mut bx = x1;
                    while bx < x2 {
                        let bx2 = (bx + cell).min(x2);
                        let (mut sr, mut sg, mut sb, mut sa, mut cnt) = (0u64, 0u64, 0u64, 0u64, 0u64);
                        for y in by..by2 {
                            for x in bx..bx2 {
                                let p = out.get_pixel(x, y).0;
                                sr += p[0] as u64;
                                sg += p[1] as u64;
                                sb += p[2] as u64;
                                sa += p[3] as u64;
                                cnt += 1;
                            }
                        }
                        if cnt > 0 {
                            let r = (sr / cnt) as f32;
                            let g = (sg / cnt) as f32;
                            let b = (sb / cnt) as f32;
                            let lum = 0.299 * r + 0.587 * g + 0.114 * b;
                            let avg = Rgba([
                                (r * (1.0 - gr) + lum * gr).round().clamp(0.0, 255.0) as u8,
                                (g * (1.0 - gr) + lum * gr).round().clamp(0.0, 255.0) as u8,
                                (b * (1.0 - gr) + lum * gr).round().clamp(0.0, 255.0) as u8,
                                (sa / cnt) as u8,
                            ]);
                            for y in by..by2 {
                                for x in bx..bx2 {
                                    out.put_pixel(x, y, avg);
                                }
                            }
                        }
                        bx = bx2;
                    }
                    by = by2;
                }
            }
            RedactMode::ColorBlock => {
                // Crisp adaptive N×N original-color blocks (default 2×2 on square avatars, zero edge slivers)
                let n = style.color_block_grid.clamp(2, 4);
                let short = rw.min(rh);
                let eff_n = if short < 16 { 1 } else { n };
                let step = (short as f32 / eff_n as f32).max(6.0);
                let cols = ((rw as f32) / step).round().max(1.0) as u32;
                let rows = ((rh as f32) / step).round().max(1.0) as u32;
                for r_i in 0..rows {
                    let by1 = y1 + (r_i * rh) / rows;
                    let by2 = y1 + ((r_i + 1) * rh) / rows;
                    for c_i in 0..cols {
                        let bx1 = x1 + (c_i * rw) / cols;
                        let bx2 = x1 + ((c_i + 1) * rw) / cols;
                        let (mut sr, mut sg, mut sb, mut sa, mut cnt) = (0u64, 0u64, 0u64, 0u64, 0u64);
                        for y in by1..by2 {
                            for x in bx1..bx2 {
                                let p = out.get_pixel(x, y).0;
                                sr += p[0] as u64;
                                sg += p[1] as u64;
                                sb += p[2] as u64;
                                sa += p[3] as u64;
                                cnt += 1;
                            }
                        }
                        if cnt > 0 {
                            let avg = Rgba([
                                (sr / cnt) as u8,
                                (sg / cnt) as u8,
                                (sb / cnt) as u8,
                                (sa / cnt) as u8,
                            ]);
                            for y in by1..by2 {
                                for x in bx1..bx2 {
                                    out.put_pixel(x, y, avg);
                                }
                            }
                        }
                    }
                }
            }
            RedactMode::Frosted => {
                apply_frosted_glass(&mut out, x1, y1, x2, y2, b.cls == MaskClass::Avatar, style.blur_sigma);
            }
            RedactMode::Blur => {
                let crop = imageops::crop_imm(&out, x1, y1, rw, rh).to_image();
                let sigma = style.blur_sigma.max(2.0);
                let blurred = imageops::blur(&crop, sigma);
                imageops::replace(&mut out, &blurred, x1 as i64, y1 as i64);
            }
        }
    }

    out
}

#[inline]
fn hash_u32(mut v: u32) -> u32 {
    v ^= v >> 16;
    v = v.wrapping_mul(0x7feb_352d);
    v ^= v >> 15;
    v = v.wrapping_mul(0x846c_a68b);
    v ^ (v >> 16)
}

/// Soft-feathered frosted glass effect (smooth Gaussian blur + micro crystal scatter + delicate grain),
/// blending seamlessly into the surrounding page with zero hard rectangular seam.
fn apply_frosted_glass(
    out: &mut RgbaImage,
    x1: u32,
    y1: u32,
    x2: u32,
    y2: u32,
    is_avatar: bool,
    strength_sigma: f32,
) {
    let (img_w, img_h) = out.dimensions();
    let rw = x2.saturating_sub(x1);
    let rh = y2.saturating_sub(y1);
    if rw < 2 || rh < 2 {
        return;
    }

    let short = rw.min(rh) as f32;
    // Scale sigma naturally with both box size and user strength slider (4..24, default 10)
    let strength_mul = (strength_sigma / 10.0).clamp(0.45, 2.2);
    let sigma = (short * 0.18 * strength_mul).clamp(3.0, 26.0);
    let feather = (short * 0.24).clamp(4.0, 24.0);
    let margin = (sigma * 1.6 + feather).ceil() as u32;

    let cx1 = x1.saturating_sub(margin);
    let cy1 = y1.saturating_sub(margin);
    let cx2 = (x2 + margin).min(img_w);
    let cy2 = (y2 + margin).min(img_h);
    let cw = cx2 - cx1;
    let ch = cy2 - cy1;

    let crop = imageops::crop_imm(out, cx1, cy1, cw, ch).to_image();
    // Apply frosted crystal micro-scatter before blur + gentle grain after blur
    let scatter_r = (short * 0.055 * strength_mul).clamp(1.5, 6.0);
    let mut scattered = crop.clone();
    for ly in 0..ch {
        for lx in 0..cw {
            let h1 = hash_u32((cx1 + lx).wrapping_mul(374_761_393) ^ (cy1 + ly).wrapping_mul(668_265_263));
            let h2 = hash_u32(h1 ^ 0x9e37_79b9);
            let dx = (((h1 & 0xffff) as f32 / 65535.0) * 2.0 - 1.0) * scatter_r;
            let dy = (((h2 & 0xffff) as f32 / 65535.0) * 2.0 - 1.0) * scatter_r;
            let sx = (lx as f32 + dx).round().clamp(0.0, (cw - 1) as f32) as u32;
            let sy = (ly as f32 + dy).round().clamp(0.0, (ch - 1) as f32) as u32;
            scattered.put_pixel(lx, ly, *crop.get_pixel(sx, sy));
        }
    }
    let blurred = imageops::blur(&scattered, sigma);

    // Composite back over `[x1 - feather .. x2 + feather]` using a smooth elliptical/pill feather mask
    let f_pad = (feather * 0.65).round() as u32;
    let fx1 = x1.saturating_sub(f_pad);
    let fy1 = y1.saturating_sub(f_pad);
    let fx2 = (x2 + f_pad).min(img_w);
    let fy2 = (y2 + f_pad).min(img_h);

    let cx_mid = (x1 as f32 + x2 as f32) * 0.5;
    let cy_mid = (y1 as f32 + y2 as f32) * 0.5;
    let hx = (rw as f32) * 0.5;
    let hy = (rh as f32) * 0.5;
    let corner_r = if is_avatar { hx.min(hy) * 0.85 } else { hy.min(10.0) };

    for py in fy1..fy2 {
        for px in fx1..fx2 {
            let dx = (px as f32 + 0.5 - cx_mid).abs();
            let dy = (py as f32 + 0.5 - cy_mid).abs();
            // Signed distance to a rounded box (positive outside, <= 0 inside)
            let qx = (dx - (hx - corner_r).max(0.0)).max(0.0);
            let qy = (dy - (hy - corner_r).max(0.0)).max(0.0);
            let sdf = (qx * qx + qy * qy).sqrt() - corner_r;

            // Smoothstep alpha: 1.0 inside box, softly fades to 0.0 across `feather` outside
            let t = (sdf / (feather * 0.65).max(1.0)).clamp(0.0, 1.0);
            let alpha = 1.0 - (t * t * (3.0 - 2.0 * t));
            if alpha <= 0.005 {
                continue;
            }

            let lx = px - cx1;
            let ly = py - cy1;
            // Subtle post-blur crystal shimmer (very fine ±7 grain, strongest near center)
            let h = hash_u32(px.wrapping_mul(1_597_334_677) ^ py.wrapping_mul(3_812_015_801));
            let grain = ((((h & 0xff) as f32 / 255.0) * 2.0 - 1.0) * 7.5) * alpha;
            let bp = blurred.get_pixel(lx, ly).0;
            let sp = out.get_pixel(px, py).0;

            let blend = |s: u8, b: u8| -> u8 {
                let v = (s as f32) * (1.0 - alpha) + ((b as f32) + grain) * alpha;
                v.round().clamp(0.0, 255.0) as u8
            };
            out.put_pixel(
                px,
                py,
                Rgba([
                    blend(sp[0], bp[0]),
                    blend(sp[1], bp[1]),
                    blend(sp[2], bp[2]),
                    sp[3],
                ]),
            );
        }
    }
}

/// Locate the default ONNX model relative to executable, macOS `.app/Contents/Resources/`, or workspace `weights/`.
pub fn find_default_model() -> Option<std::path::PathBuf> {
    let candidates = [
        std::env::current_exe()
            .ok()
            .and_then(|p| p.parent().and_then(|d| d.parent()).map(|c| c.join("Resources").join("yolox_tiny_masker.onnx"))),
        std::env::current_exe()
            .ok()
            .and_then(|p| p.parent().map(|d| d.join("yolox_tiny_masker.onnx"))),
        std::env::current_exe()
            .ok()
            .and_then(|p| p.parent().map(|d| d.join("weights").join("yolox_tiny_masker.onnx"))),
        Some(std::path::PathBuf::from("weights/yolox_tiny_masker.onnx")),
        Some(std::path::PathBuf::from("../weights/yolox_tiny_masker.onnx")),
        Some(std::path::PathBuf::from("../../weights/yolox_tiny_masker.onnx")),
    ];
    for cand in candidates.into_iter().flatten() {
        if cand.is_file() {
            return Some(cand);
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tile_plan_single_pass_for_mobile_and_720p() {
        let p = build_tile_plan(390, 844);
        assert!(p.include_global && p.tiles.is_empty());
        let p2 = build_tile_plan(1280, 720);
        assert!(p2.include_global && p2.tiles.is_empty());
    }

    #[test]
    fn tile_plan_2d_wide_desktop_and_tall_mobile() {
        let p = build_tile_plan(2000, 1139);
        assert!(p.include_global);
        assert_eq!(p.tiles.len(), 2);
        assert_eq!(p.tiles[0].0, 0);
        assert_eq!(p.tiles[1].0 + p.tiles[1].2, 2000);
        assert!(p.tiles[0].2 > 1000 && p.tiles[0].2 < 1200);

        let p2k = build_tile_plan(2560, 1440);
        assert!(p2k.include_global);
        assert_eq!(p2k.tiles.len(), 6); // 3x2

        let ptall = build_tile_plan(780, 3800);
        assert!(!ptall.include_global);
        assert!(ptall.tiles.len() >= 4);
        assert_eq!(ptall.tiles.last().unwrap().1 + ptall.tiles.last().unwrap().3, 3800);
    }

    #[test]
    fn merge_nms_suppresses_clipped_boundary_fragment() {
        let full = MaskBox {
            id: 0,
            cls: MaskClass::Username,
            rect: [100.0, 200.0, 220.0, 224.0],
            score: 0.90,
            enabled: true,
        };
        let frag = MaskBox {
            id: 0,
            cls: MaskClass::Username,
            rect: [100.0, 200.0, 140.0, 224.0],
            score: 0.65,
            enabled: true,
        };
        let kept = merge_nms(vec![frag, full], 0.45);
        assert_eq!(kept.len(), 1);
        assert!((kept[0].rect[2] - 220.0).abs() < 1e-3);
    }

    #[test]
    fn color_block_produces_exact_2x2_quadrants_preserving_color() {
        let mut img = RgbaImage::new(40, 40);
        for y in 0..40 {
            for x in 0..40 {
                let col = match (x < 20, y < 20) {
                    (true, true) => Rgba([200, 40, 40, 255]),
                    (false, true) => Rgba([40, 200, 40, 255]),
                    (true, false) => Rgba([40, 40, 200, 255]),
                    (false, false) => Rgba([220, 220, 40, 255]),
                };
                img.put_pixel(x, y, col);
            }
        }
        let b = MaskBox {
            id: 1,
            cls: MaskClass::Avatar,
            rect: [0.0, 0.0, 40.0, 40.0],
            score: 0.99,
            enabled: true,
        };
        let style = MaskStyle {
            mode: RedactMode::ColorBlock,
            color_block_grid: 2,
            pad_ratio: 0.0,
            ..MaskStyle::default()
        };
        let out = apply_masks(&img, &[b], 0.3, &style);
        assert_eq!(out.get_pixel(5, 5).0, [200, 40, 40, 255]);
        assert_eq!(out.get_pixel(30, 5).0, [40, 200, 40, 255]);
        assert_eq!(out.get_pixel(5, 30).0, [40, 40, 200, 255]);
        assert_eq!(out.get_pixel(30, 30).0, [220, 220, 40, 255]);
    }

    #[test]
    fn frosted_glass_blends_smoothly_without_panicking() {
        let mut img = RgbaImage::from_pixel(80, 80, Rgba([255, 255, 255, 255]));
        for y in 20..60 {
            for x in 20..60 {
                img.put_pixel(x, y, Rgba([30, 90, 210, 255]));
            }
        }
        let b = MaskBox {
            id: 1,
            cls: MaskClass::Avatar,
            rect: [20.0, 20.0, 60.0, 60.0],
            score: 0.95,
            enabled: true,
        };
        let style = MaskStyle {
            mode: RedactMode::Frosted,
            blur_sigma: 12.0,
            ..MaskStyle::default()
        };
        let out = apply_masks(&img, &[b], 0.3, &style);
        // Far corner remains untouched white; center retains bluish average tone
        assert_eq!(out.get_pixel(0, 0).0, [255, 255, 255, 255]);
        let mid = out.get_pixel(40, 40).0;
        assert!(mid[2] > mid[0], "frosted center should keep blue tint: {mid:?}");
    }
}
