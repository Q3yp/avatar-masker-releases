//! Minimal C-ABI FFI bridge exposing `masker-core` to Flutter (Android `libmasker_ffi.so`
//! and iOS `libmasker_ffi.a`) via `dart:ffi`.

use std::ffi::{CStr, CString};
use std::os::raw::c_char;
use std::path::Path;

use masker_core::{apply_masks, DetectConfig, MaskBox, MaskStyle, MaskerEngine};
use serde::Serialize;

/// Opaque engine handle owned by the mobile caller.
pub struct MaskerHandle {
    engine: MaskerEngine,
}

#[derive(Serialize)]
struct DetectOk {
    ok: bool,
    width: u32,
    height: u32,
    elapsed_ms: f32,
    boxes: Vec<MaskBox>,
}

#[derive(Serialize)]
struct StatusOk {
    ok: bool,
}

#[derive(Serialize)]
struct StatusErr {
    ok: bool,
    error: String,
}

fn to_c_string(s: String) -> *mut c_char {
    let clean = s.replace('\0', "");
    CString::new(clean)
        .unwrap_or_else(|_| CString::new("{\"ok\":false,\"error\":\"utf8\"}").unwrap())
        .into_raw()
}

fn json_err(msg: impl Into<String>) -> *mut c_char {
    let payload = serde_json::to_string(&StatusErr {
        ok: false,
        error: msg.into(),
    })
    .unwrap_or_else(|_| "{\"ok\":false,\"error\":\"serialize\"}".to_string());
    to_c_string(payload)
}

unsafe fn read_c_str(ptr: *const c_char) -> Result<String, String> {
    if ptr.is_null() {
        return Err("null string pointer".to_string());
    }
    CStr::from_ptr(ptr)
        .to_str()
        .map(|s| s.to_string())
        .map_err(|e| format!("invalid utf-8: {e}"))
}

#[no_mangle]
pub unsafe extern "C" fn masker_engine_create(
    model_path: *const c_char,
    err_out: *mut *mut c_char,
) -> *mut MaskerHandle {
    if !err_out.is_null() {
        *err_out = std::ptr::null_mut();
    }
    let path = match read_c_str(model_path) {
        Ok(p) => p,
        Err(e) => {
            if !err_out.is_null() {
                *err_out = to_c_string(e);
            }
            return std::ptr::null_mut();
        }
    };
    match MaskerEngine::from_file(&path) {
        Ok(engine) => Box::into_raw(Box::new(MaskerHandle { engine })),
        Err(e) => {
            if !err_out.is_null() {
                *err_out = to_c_string(format!("{e:#}"));
            }
            std::ptr::null_mut()
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn masker_engine_free(handle: *mut MaskerHandle) {
    if !handle.is_null() {
        drop(Box::from_raw(handle));
    }
}

fn open_image_by_content(path: &str) -> Result<image::DynamicImage, String> {
    image::ImageReader::open(path)
        .map_err(|e| format!("open image failed: {e}"))?
        .with_guessed_format()
        .map_err(|e| format!("detect image format failed: {e}"))?
        .decode()
        .map_err(|e| format!("decode image failed: {e}"))
}

#[no_mangle]
pub unsafe extern "C" fn masker_detect_file(
    handle: *const MaskerHandle,
    img_path: *const c_char,
    slice_2d: bool,
) -> *mut c_char {
    if handle.is_null() {
        return json_err("engine handle is null");
    }
    let path = match read_c_str(img_path) {
        Ok(p) => p,
        Err(e) => return json_err(e),
    };
    let img = match open_image_by_content(&path) {
        Ok(i) => i,
        Err(e) => return json_err(e),
    };
    let (width, height) = (img.width(), img.height());
    let cfg = DetectConfig {
        slice_tall: slice_2d,
        ..DetectConfig::default()
    };
    match (*handle).engine.detect(&img, &cfg) {
        Ok((boxes, elapsed_ms)) => {
            let payload = serde_json::to_string(&DetectOk {
                ok: true,
                width,
                height,
                elapsed_ms,
                boxes,
            })
            .unwrap_or_else(|e| format!("{{\"ok\":false,\"error\":\"{e}\"}}"));
            to_c_string(payload)
        }
        Err(e) => json_err(format!("detect failed: {e:#}")),
    }
}

#[no_mangle]
pub unsafe extern "C" fn masker_render_file(
    orig_path: *const c_char,
    out_path: *const c_char,
    boxes_json: *const c_char,
    style_json: *const c_char,
    conf_threshold: f32,
) -> *mut c_char {
    let orig_p = match read_c_str(orig_path) {
        Ok(p) => p,
        Err(e) => return json_err(e),
    };
    let out_p = match read_c_str(out_path) {
        Ok(p) => p,
        Err(e) => return json_err(e),
    };
    let boxes_str = match read_c_str(boxes_json) {
        Ok(s) => s,
        Err(e) => return json_err(e),
    };
    let style_str = match read_c_str(style_json) {
        Ok(s) => s,
        Err(e) => return json_err(e),
    };

    let boxes: Vec<MaskBox> = match serde_json::from_str(&boxes_str) {
        Ok(b) => b,
        Err(e) => return json_err(format!("invalid boxes_json: {e}")),
    };
    let style: MaskStyle = match serde_json::from_str(&style_str) {
        Ok(s) => s,
        Err(e) => return json_err(format!("invalid style_json: {e}")),
    };

    let orig = match open_image_by_content(&orig_p) {
        Ok(im) => im.to_rgba8(),
        Err(e) => return json_err(format!("open orig failed: {e}")),
    };
    let masked = apply_masks(&orig, &boxes, conf_threshold, &style);

    let out_path_ref = Path::new(&out_p);
    let is_jpg = out_path_ref
        .extension()
        .and_then(|e| e.to_str())
        .map(|s| matches!(s.to_ascii_lowercase().as_str(), "jpg" | "jpeg"))
        .unwrap_or(false);

    let save_res = if is_jpg {
        image::DynamicImage::ImageRgba8(masked)
            .to_rgb8()
            .save(out_path_ref)
    } else {
        masked.save(out_path_ref)
    };
    match save_res {
        Ok(()) => to_c_string(serde_json::to_string(&StatusOk { ok: true }).unwrap()),
        Err(e) => json_err(format!("save failed: {e}")),
    }
}

#[no_mangle]
pub unsafe extern "C" fn masker_string_free(ptr: *mut c_char) {
    if !ptr.is_null() {
        drop(CString::from_raw(ptr));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    #[test]
    fn ffi_end_to_end_detect_and_render_int8() {
        let model = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("../../../weights/yolox_tiny_masker_int8.onnx");
        if !model.is_file() {
            return;
        }
        let img_path = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("../../../data/preview/preview_synth_xhs_web_desktop_00.jpg");
        if !img_path.is_file() {
            return;
        }
        let out_path = std::env::temp_dir().join("masker_ffi_test_out.png");
        // Regression test: JPEG bytes saved under a `.png` filename (Android photo picker copy)
        let fake_png = std::env::temp_dir().join("masker_ffi_fake_orig.png");
        std::fs::copy(&img_path, &fake_png).unwrap();

        unsafe {
            let c_model = CString::new(model.to_string_lossy().as_ref()).unwrap();
            let mut err: *mut c_char = std::ptr::null_mut();
            let handle = masker_engine_create(c_model.as_ptr(), &mut err);
            assert!(!handle.is_null(), "engine create failed");
            assert!(err.is_null());

            let c_img = CString::new(fake_png.to_string_lossy().as_ref()).unwrap();
            let det_ptr = masker_detect_file(handle, c_img.as_ptr(), true);
            let det_str = CStr::from_ptr(det_ptr).to_str().unwrap().to_string();
            masker_string_free(det_ptr);

            let det_val: serde_json::Value = serde_json::from_str(&det_str).unwrap();
            assert_eq!(det_val["ok"], true);
            let boxes_json = serde_json::to_string(&det_val["boxes"]).unwrap();
            let style_json = serde_json::to_string(&MaskStyle::default()).unwrap();

            let c_out = CString::new(out_path.to_string_lossy().as_ref()).unwrap();
            let c_boxes = CString::new(boxes_json).unwrap();
            let c_style = CString::new(style_json).unwrap();
            let ren_ptr = masker_render_file(
                c_img.as_ptr(),
                c_out.as_ptr(),
                c_boxes.as_ptr(),
                c_style.as_ptr(),
                0.30,
            );
            let ren_str = CStr::from_ptr(ren_ptr).to_str().unwrap().to_string();
            masker_string_free(ren_ptr);
            assert!(ren_str.contains("\"ok\":true"), "render failed: {ren_str}");
            assert!(out_path.is_file());
            let _ = std::fs::remove_file(&out_path);
            let _ = std::fs::remove_file(&fake_png);

            masker_engine_free(handle);
        }
    }
}
