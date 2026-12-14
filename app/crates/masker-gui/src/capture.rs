//! Cross-platform primary-screen capture (`xcap`) + programmatic tray icon generator.

use anyhow::{anyhow, Result};
use image::RgbaImage;
use tray_icon::Icon;

pub struct ScreenCapture {
    pub image: RgbaImage,
    /// Logical (DPI-scaled) monitor origin and dimensions for positioning borderless overlays/banners.
    pub logical_x: f32,
    pub logical_y: f32,
    pub logical_w: f32,
    pub logical_h: f32,
    pub scale_factor: f32,
}

/// Capture the primary monitor immediately before showing the fullscreen snipping overlay.
pub fn capture_primary_screen() -> Result<ScreenCapture> {
    let monitors = xcap::Monitor::all().map_err(|e| anyhow!("无法枚举显示器: {e}"))?;
    let monitor = monitors
        .into_iter()
        .find(|m| m.is_primary().unwrap_or(false))
        .or_else(|| xcap::Monitor::all().ok().and_then(|v| v.into_iter().next()))
        .ok_or_else(|| anyhow!("未检测到可用显示器"))?;

    let scale = monitor.scale_factor().unwrap_or(1.0).max(0.5);
    let mon_x = monitor.x().unwrap_or(0) as f32 / scale;
    let mon_y = monitor.y().unwrap_or(0) as f32 / scale;
    let img = monitor
        .capture_image()
        .map_err(|e| anyhow!("屏幕捕获失败: {e}"))?;
    let (pw, ph) = img.dimensions();

    Ok(ScreenCapture {
        image: img,
        logical_x: mon_x,
        logical_y: mon_y,
        logical_w: pw as f32 / scale,
        logical_h: ph as f32 / scale,
        scale_factor: scale,
    })
}

/// Generate a crisp 32x32 RGBA system tray icon (dark rounded tile with a clean 2x2 mosaic emblem).
pub fn build_tray_icon() -> Result<Icon> {
    let size = 32u32;
    let mut rgba = vec![0u8; (size * size * 4) as usize];

    for y in 0..size {
        for x in 0..size {
            let idx = ((y * size + x) * 4) as usize;
            // Rounded square mask (radius 7px)
            let dx = if x < 7 {
                7 - x
            } else if x >= size - 7 {
                x - (size - 8)
            } else {
                0
            };
            let dy = if y < 7 {
                7 - y
            } else if y >= size - 7 {
                y - (size - 8)
            } else {
                0
            };
            if dx * dx + dy * dy > 49 {
                continue;
            }

            // Default obsidian tile background
            let mut col = [18u8, 22, 30, 255];

            // Crisp 3x3 mosaic square grid inside (7..25)
            if (7..25).contains(&x) && (7..25).contains(&y) {
                let gx = (x - 7) / 6;
                let gy = (y - 7) / 6;
                let lx = (x - 7) % 6;
                let ly = (y - 7) % 6;
                if lx < 5 && ly < 5 {
                    col = match (gx + gy) % 3 {
                        0 => [16, 185, 129, 255],  // emerald
                        1 => [236, 240, 246, 255], // crisp light
                        _ => [100, 116, 139, 255], // slate
                    };
                }
            }

            rgba[idx..idx + 4].copy_from_slice(&col);
        }
    }

    Icon::from_rgba(rgba, size, size).map_err(|e| anyhow!("创建托盘图标失败: {e}"))
}
