//! Quick CLI verification binary for `masker-core` (accuracy + pure-Rust CPU latency benchmark).

use std::path::PathBuf;

use anyhow::Result;
use masker_core::{apply_masks, DetectConfig, MaskClass, MaskStyle, MaskerEngine};

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    if args.len() < 3 {
        eprintln!("Usage: masker-bench <model.onnx> <image_path> [output_path]");
        std::process::exit(2);
    }
    let model_path = PathBuf::from(&args[1]);
    let img_path = PathBuf::from(&args[2]);
    let out_path = args.get(3).map(PathBuf::from);
    let mode_arg = args.get(4).map(|s| s.as_str()).unwrap_or("mosaic");

    let t_load = std::time::Instant::now();
    let engine = MaskerEngine::from_file(&model_path)?;
    println!(
        "Loaded ONNX model in {:.1} ms: {}",
        t_load.elapsed().as_secs_f32() * 1000.0,
        model_path.display()
    );

    let img = image::open(&img_path)?;
    let cfg = DetectConfig::default();

    // Warmup + 3 timed runs
    let (boxes, ms0) = engine.detect(&img, &cfg)?;
    let (_, ms1) = engine.detect(&img, &cfg)?;
    let (_, ms2) = engine.detect(&img, &cfg)?;

    let conf_thr = 0.30;
    let n_av = boxes.iter().filter(|b| b.cls == MaskClass::Avatar && b.score >= conf_thr).count();
    let n_un = boxes.iter().filter(|b| b.cls == MaskClass::Username && b.score >= conf_thr).count();
    println!(
        "Image: {} ({}x{}) | av={} un={} | run0={:.1}ms run1={:.1}ms run2={:.1}ms",
        img_path.display(),
        img.width(),
        img.height(),
        n_av,
        n_un,
        ms0,
        ms1,
        ms2
    );

    if let Some(out) = out_path {
        let mut style = MaskStyle::default();
        if mode_arg.eq_ignore_ascii_case("colorblock") {
            style.mode = masker_core::RedactMode::ColorBlock;
        } else if mode_arg.eq_ignore_ascii_case("frosted") {
            style.mode = masker_core::RedactMode::Frosted;
        } else if mode_arg.eq_ignore_ascii_case("blur") {
            style.mode = masker_core::RedactMode::Blur;
        } else if mode_arg.eq_ignore_ascii_case("solid") {
            style.mode = masker_core::RedactMode::Solid;
        }
        let masked = apply_masks(&img.to_rgba8(), &boxes, conf_thr, &style);
        let is_jpg = out
            .extension()
            .and_then(|e| e.to_str())
            .map(|s| matches!(s.to_ascii_lowercase().as_str(), "jpg" | "jpeg"))
            .unwrap_or(false);
        if is_jpg {
            image::DynamicImage::ImageRgba8(masked).to_rgb8().save(&out)?;
        } else {
            masked.save(&out)?;
        }
        println!("Saved masked image -> {}", out.display());
    }
    Ok(())
}
