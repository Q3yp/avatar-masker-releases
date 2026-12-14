//! Non-destructive local History Gallery storage.
//!
//! Each item stores `orig.png`, `masked.png`, and `meta.json` (boxes + style + threshold),
//! so any previously masked screenshot can be reopened from the Gallery to un-mask a
//! false positive or add manual masks at any time.

use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};

use anyhow::Result;
use image::{DynamicImage, RgbaImage};
use masker_core::{MaskBox, MaskStyle};
use serde::{Deserialize, Serialize};

use crate::config::app_data_dir;

static ID_SEQ: AtomicU64 = AtomicU64::new(0);

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HistoryMeta {
    pub id: String,
    pub created_ts: u64,
    pub width: u32,
    pub height: u32,
    pub boxes: Vec<MaskBox>,
    pub style: MaskStyle,
    pub conf_threshold: f32,
    pub detect_ms: f32,
    pub source_label: String,
    /// Optional batch identifier so batch-processed images can be filtered in the Gallery.
    #[serde(default)]
    pub batch_id: Option<String>,
    /// Optional exported batch file path; edits in Editor automatically sync back to this file.
    #[serde(default)]
    pub batch_output_path: Option<PathBuf>,
}

#[derive(Clone)]
pub struct HistoryStore {
    root: PathBuf,
}

impl HistoryStore {
    pub fn open_default() -> Self {
        let root = app_data_dir().join("history");
        let _ = std::fs::create_dir_all(&root);
        Self { root }
    }

    pub fn entry_dir(&self, id: &str) -> PathBuf {
        self.root.join(id)
    }

    pub fn orig_path(&self, id: &str) -> PathBuf {
        self.entry_dir(id).join("orig.png")
    }

    pub fn masked_path(&self, id: &str) -> PathBuf {
        self.entry_dir(id).join("masked.png")
    }

    pub fn meta_path(&self, id: &str) -> PathBuf {
        self.entry_dir(id).join("meta.json")
    }

    pub fn list(&self) -> Vec<HistoryMeta> {
        let mut items = Vec::new();
        if let Ok(entries) = std::fs::read_dir(&self.root) {
            for e in entries.flatten() {
                let p = e.path().join("meta.json");
                if let Ok(txt) = std::fs::read_to_string(&p) {
                    if let Ok(meta) = serde_json::from_str::<HistoryMeta>(&txt) {
                        if self.masked_path(&meta.id).is_file() {
                            items.push(meta);
                        }
                    }
                }
            }
        }
        items.sort_by(|a, b| b.created_ts.cmp(&a.created_ts).then_with(|| b.id.cmp(&a.id)));
        items
    }

    pub fn save_new(
        &self,
        orig: &RgbaImage,
        masked: &RgbaImage,
        boxes: Vec<MaskBox>,
        style: MaskStyle,
        conf_threshold: f32,
        detect_ms: f32,
        source_label: impl Into<String>,
    ) -> Result<HistoryMeta> {
        self.save_new_with_batch(
            orig,
            masked,
            boxes,
            style,
            conf_threshold,
            detect_ms,
            source_label,
            None,
            None,
        )
    }

    #[allow(clippy::too_many_arguments)]
    pub fn save_new_with_batch(
        &self,
        orig: &RgbaImage,
        masked: &RgbaImage,
        boxes: Vec<MaskBox>,
        style: MaskStyle,
        conf_threshold: f32,
        detect_ms: f32,
        source_label: impl Into<String>,
        batch_id: Option<String>,
        batch_output_path: Option<PathBuf>,
    ) -> Result<HistoryMeta> {
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default();
        let seq = ID_SEQ.fetch_add(1, Ordering::Relaxed) % 1000;
        let id = format!("{}_{:03}", now.as_millis(), seq);
        let dir = self.entry_dir(&id);
        std::fs::create_dir_all(&dir)?;

        orig.save(self.orig_path(&id))?;
        masked.save(self.masked_path(&id))?;

        let meta = HistoryMeta {
            id: id.clone(),
            created_ts: now.as_secs(),
            width: orig.width(),
            height: orig.height(),
            boxes,
            style,
            conf_threshold,
            detect_ms,
            source_label: source_label.into(),
            batch_id,
            batch_output_path,
        };
        std::fs::write(self.meta_path(&id), serde_json::to_string_pretty(&meta)?)?;
        Ok(meta)
    }

    pub fn update(
        &self,
        id: &str,
        masked: &RgbaImage,
        boxes: &[MaskBox],
        style: &MaskStyle,
        conf_threshold: f32,
    ) -> Result<HistoryMeta> {
        let mut meta: HistoryMeta =
            serde_json::from_str(&std::fs::read_to_string(self.meta_path(id))?)?;
        meta.boxes = boxes.to_vec();
        meta.style = style.clone();
        meta.conf_threshold = conf_threshold;
        masked.save(self.masked_path(id))?;
        // If this item came from a batch export, keep the exported file in sync with edits
        if let Some(out_p) = &meta.batch_output_path {
            if out_p.parent().map(|p| p.exists()).unwrap_or(false) {
                let ext = out_p
                    .extension()
                    .and_then(|e| e.to_str())
                    .map(|s| s.to_ascii_lowercase());
                if matches!(ext.as_deref(), Some("jpg" | "jpeg")) {
                    let _ = DynamicImage::ImageRgba8(masked.clone())
                        .to_rgb8()
                        .save(out_p);
                } else {
                    let _ = masked.save(out_p);
                }
            }
        }
        std::fs::write(self.meta_path(id), serde_json::to_string_pretty(&meta)?)?;
        Ok(meta)
    }

    pub fn delete(&self, id: &str) {
        let _ = std::fs::remove_dir_all(self.entry_dir(id));
    }

    pub fn load_orig(&self, id: &str) -> Result<RgbaImage> {
        Ok(image::open(self.orig_path(id))?.to_rgba8())
    }

    pub fn load_masked(&self, id: &str) -> Result<RgbaImage> {
        Ok(image::open(self.masked_path(id))?.to_rgba8())
    }
}
