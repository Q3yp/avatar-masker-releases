#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod capture;
mod config;
mod history;
mod icons;
mod platform;

use std::borrow::Cow;
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::Arc;
use std::time::{Duration, Instant};

use anyhow::Result;
use eframe::egui;
use egui::{
    Align2, Color32, ColorImage, CornerRadius, FontData, FontDefinitions, FontFamily, Key,
    Modifiers, Order, Pos2, Rect, Sense, Shadow, Stroke, StrokeKind, TextureHandle, TextureOptions,
    Vec2, ViewportCommand, WindowLevel,
};
use global_hotkey::hotkey::HotKey;
use global_hotkey::{GlobalHotKeyEvent, GlobalHotKeyManager, HotKeyState};
use image::{imageops, DynamicImage, RgbaImage};
use masker_core::{
    apply_masks, find_default_model, DetectConfig, MaskBox, MaskClass, MaskerEngine, RedactMode,
};
use tray_icon::menu::{Menu, MenuEvent, MenuItem, PredefinedMenuItem};
use tray_icon::{MouseButton, MouseButtonState, TrayIcon, TrayIconBuilder, TrayIconEvent};

use crate::capture::{build_tray_icon, capture_primary_screen, ScreenCapture};
use crate::config::{egui_key_to_hotkey_str, parse_hotkey, AppConfig};
use crate::history::{HistoryMeta, HistoryStore};
use crate::icons::{icon_button, paint_icon, Icon};

// ---------------------------------------------------------------------------
// Palette — Minimal Light Canvas + WeChat-style Graphite Icon Toolbar
// ---------------------------------------------------------------------------

const CANVAS_BG: Color32 = Color32::from_rgb(244, 245, 247);
const SURFACE: Color32 = Color32::from_rgb(255, 255, 255);
const SURFACE_SUBTLE: Color32 = Color32::from_rgb(235, 237, 241);
const BORDER: Color32 = Color32::from_rgb(224, 227, 233);
const INK: Color32 = Color32::from_rgb(24, 27, 34);
const INK_MUTED: Color32 = Color32::from_rgb(115, 122, 134);

// WeChat-inspired floating bar tokens
const BAR_BG: Color32 = Color32::from_rgb(35, 37, 41);
const BAR_BORDER: Color32 = Color32::from_rgb(56, 59, 66);
const BAR_HOVER: Color32 = Color32::from_rgb(54, 57, 64);
const BAR_ACTIVE: Color32 = Color32::from_rgb(44, 62, 53);
const BAR_ICON: Color32 = Color32::from_rgb(218, 221, 227);
const BAR_ICON_DIM: Color32 = Color32::from_rgb(106, 112, 122);
const BAR_DIVIDER: Color32 = Color32::from_rgb(62, 65, 72);

const ACCENT: Color32 = Color32::from_rgb(24, 27, 34);
const WECHAT_GREEN: Color32 = Color32::from_rgb(7, 193, 96);
const ACCENT_GREEN: Color32 = Color32::from_rgb(7, 193, 96);
const ACCENT_BLUE: Color32 = Color32::from_rgb(59, 130, 246);
const DANGER: Color32 = Color32::from_rgb(239, 68, 68);

const MAIN_WIN_SIZE: [f32; 2] = [840.0, 640.0];
const BANNER_SIZE: [f32; 2] = [280.0, 212.0];
const BANNER_AUTO_HIDE_SECS: f32 = 6.5;

// ---------------------------------------------------------------------------
// Events & Surface State Machine
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum SurfaceMode {
    Hidden,
    Gallery,
    Editor,
    Snipping,
    Banner,
}

enum AppEvent {
    ModelLoaded(Result<Arc<MaskerEngine>, String>),
    TriggerSnip,
    OpenGallery,
    ReopenFromOs,
    OpenFile(PathBuf),
    OpenBatch,
    QuitApp,
    ScreenCaptured(Result<ScreenCapture, String>),
    CaptureProcessed {
        meta: HistoryMeta,
        masked_rgba: RgbaImage,
        copied: bool,
        open_editor_directly: bool,
    },
    ProcessFailed(String),
    BatchProgress {
        index: usize,
        status: BatchItemStatus,
    },
    BatchItemSaved {
        meta: HistoryMeta,
        masked_rgba: RgbaImage,
    },
    BatchDone {
        batch_id: String,
        total: usize,
        ok: usize,
        out_dir: PathBuf,
    },
}

#[derive(Clone, Debug)]
struct BatchFilter {
    batch_id: String,
    out_dir: PathBuf,
}

#[derive(Clone, Debug)]
enum BatchItemStatus {
    Pending,
    Running,
    Done(usize),
    Failed,
}

#[derive(Clone, Debug)]
struct BatchItem {
    path: PathBuf,
    status: BatchItemStatus,
}

struct SnipState {
    capture: ScreenCapture,
    tex: Option<TextureHandle>,
    drag_start: Option<Pos2>,
    drag_cur: Option<Pos2>,
    reassert_frames: u8,
}

struct BannerState {
    meta: HistoryMeta,
    thumb_tex: Option<TextureHandle>,
    shown_at: Instant,
    copied: bool,
}

// ---------------------------------------------------------------------------
// Main App
// ---------------------------------------------------------------------------

struct MaskerApp {
    // Persistent config + history
    cfg: AppConfig,
    history: HistoryStore,
    history_items: Vec<HistoryMeta>,
    thumb_cache: HashMap<String, TextureHandle>,

    // Engine
    engine: Option<Arc<MaskerEngine>>,
    model_ready: bool,
    model_err: Option<String>,

    // Tray & Hotkey handles (must live for lifetime of app)
    _tray: Option<TrayIcon>,
    hotkey_mgr: Option<GlobalHotKeyManager>,
    active_hotkey: Option<HotKey>,
    hotkey_err: Option<String>,
    recording_hotkey: bool,

    // Channel
    tx: Sender<AppEvent>,
    rx: Receiver<AppEvent>,

    // Surface state
    surface: SurfaceMode,
    return_to_tray_after_snip: bool,
    snip_pending: bool,
    macos_hook_installed: bool,
    quitting: bool,
    pending_jobs: Vec<(RgbaImage, String, bool)>,
    pending_demo_banner: bool,

    // Snip overlay state
    snip: Option<SnipState>,
    last_screen_size: (f32, f32),

    // Post-capture floating banner state
    banner: Option<BannerState>,

    // Active Editor document
    editing_id: Option<String>,
    orig_rgba: Option<RgbaImage>,
    masked_rgba: Option<RgbaImage>,
    orig_tex: Option<TextureHandle>,
    masked_tex: Option<TextureHandle>,
    boxes: Vec<MaskBox>,
    undo_stack: Vec<Vec<MaskBox>>,
    next_manual_id: u64,
    preview_dirty: bool,
    editor_needs_persist: bool,
    peek_original: bool,
    show_editor_settings: bool,
    show_app_settings: bool,
    zoom: f32,
    pan: Vec2,
    fit_next: bool,
    drag_start_img: Option<Pos2>,
    drag_cur_img: Option<Pos2>,

    // Toast
    toast: Option<(String, Instant)>,

    // Batch floating window & Gallery batch-filter view
    show_batch: bool,
    batch_items: Vec<BatchItem>,
    batch_out_dir: Option<PathBuf>,
    batch_running: bool,
    batch_done: usize,
    active_batch_filter: Option<BatchFilter>,
    last_batch_filter: Option<BatchFilter>,
}

impl MaskerApp {
    fn new(cc: &eframe::CreationContext<'_>, cli_arg: Option<String>) -> Self {
        install_cjk_fonts(&cc.egui_ctx);
        apply_clean_light_theme(&cc.egui_ctx);

        let cfg = AppConfig::load();
        let history = HistoryStore::open_default();
        let history_items = history.list();

        let (tx, rx) = mpsc::channel();

        // Setup System Tray
        let tray_menu = Menu::new();
        let item_snip = MenuItem::new(format!("区域截图打码 ({})", cfg.hotkey), true, None);
        let item_gallery = MenuItem::new("打开历史图库", true, None);
        let item_batch = MenuItem::new("批量处理…", true, None);
        let item_quit = MenuItem::new("退出打码助手", true, None);
        let id_snip = item_snip.id().clone();
        let id_gallery = item_gallery.id().clone();
        let id_batch = item_batch.id().clone();
        let id_quit = item_quit.id().clone();

        let _ = tray_menu.append(&item_snip);
        let _ = tray_menu.append(&item_gallery);
        let _ = tray_menu.append(&item_batch);
        let _ = tray_menu.append(&PredefinedMenuItem::separator());
        let _ = tray_menu.append(&item_quit);

        let tray = build_tray_icon().ok().and_then(|icon| {
            TrayIconBuilder::new()
                .with_menu(Box::new(tray_menu))
                .with_tooltip(format!("打码助手 · {} 截图自动打码", cfg.hotkey))
                .with_icon(icon)
                .build()
                .ok()
        });

        // Setup Global Hotkey
        let hotkey_mgr = GlobalHotKeyManager::new().ok();
        let mut active_hotkey = None;
        let mut hotkey_err = None;
        if let Some(mgr) = &hotkey_mgr {
            match parse_hotkey(&cfg.hotkey) {
                Ok(hk) => match mgr.register(hk) {
                    Ok(()) => active_hotkey = Some(hk),
                    Err(e) => hotkey_err = Some(format!("快捷键 {} 注册失败: {e}", cfg.hotkey)),
                },
                Err(e) => hotkey_err = Some(format!("{e}")),
            }
        } else {
            hotkey_err = Some("全局快捷键初始化失败".into());
        }

        // Background daemon listener thread (keeps hotkey & tray alive even when window is hidden!)
        let tx_bg = tx.clone();
        let ctx_bg = cc.egui_ctx.clone();
        std::thread::spawn(move || loop {
            let mut woke = false;

            while let Ok(ev) = GlobalHotKeyEvent::receiver().try_recv() {
                if ev.state == HotKeyState::Pressed {
                    let _ = tx_bg.send(AppEvent::TriggerSnip);
                    woke = true;
                }
            }
            while let Ok(ev) = MenuEvent::receiver().try_recv() {
                if ev.id == id_snip {
                    let _ = tx_bg.send(AppEvent::TriggerSnip);
                    woke = true;
                } else if ev.id == id_gallery {
                    let _ = tx_bg.send(AppEvent::OpenGallery);
                    woke = true;
                } else if ev.id == id_batch {
                    let _ = tx_bg.send(AppEvent::OpenBatch);
                    woke = true;
                } else if ev.id == id_quit {
                    let _ = tx_bg.send(AppEvent::QuitApp);
                    woke = true;
                }
            }
            while let Ok(ev) = TrayIconEvent::receiver().try_recv() {
                if let TrayIconEvent::Click {
                    button: MouseButton::Left,
                    button_state: MouseButtonState::Up,
                    ..
                } = ev
                {
                    let _ = tx_bg.send(AppEvent::OpenGallery);
                    woke = true;
                }
            }

            if woke {
                ctx_bg.request_repaint();
            }
            std::thread::sleep(Duration::from_millis(35));
        });

        let mut app = Self {
            cfg,
            history,
            history_items,
            thumb_cache: HashMap::new(),
            engine: None,
            model_ready: false,
            model_err: None,
            _tray: tray,
            hotkey_mgr,
            active_hotkey,
            hotkey_err,
            recording_hotkey: false,
            tx,
            rx,
            surface: SurfaceMode::Gallery,
            return_to_tray_after_snip: false,
            snip_pending: false,
            macos_hook_installed: false,
            quitting: false,
            pending_jobs: Vec::new(),
            pending_demo_banner: false,
            snip: None,
            last_screen_size: (1536.0, 864.0),
            banner: None,
            editing_id: None,
            orig_rgba: None,
            masked_rgba: None,
            orig_tex: None,
            masked_tex: None,
            boxes: Vec::new(),
            undo_stack: Vec::new(),
            next_manual_id: 100_000,
            preview_dirty: false,
            editor_needs_persist: false,
            peek_original: false,
            show_editor_settings: false,
            show_app_settings: false,
            zoom: 1.0,
            pan: Vec2::ZERO,
            fit_next: true,
            drag_start_img: None,
            drag_cur_img: None,
            toast: None,
            show_batch: false,
            batch_items: Vec::new(),
            batch_out_dir: None,
            batch_running: false,
            batch_done: 0,
            active_batch_filter: None,
            last_batch_filter: None,
        };

        // Install macOS Dock/Finder reopen hook + cross-platform single-instance wakeup listener
        {
            let tx_os = app.tx.clone();
            let ctx_os = cc.egui_ctx.clone();
            app.macos_hook_installed = platform::install_macos_reopen_hook(move || {
                let _ = tx_os.send(AppEvent::ReopenFromOs);
                ctx_os.request_repaint();
            });
        }
        {
            let tx_si = app.tx.clone();
            let ctx_si = cc.egui_ctx.clone();
            platform::start_single_instance_listener(move |open_path| {
                if let Some(p) = open_path {
                    let _ = tx_si.send(AppEvent::OpenFile(p));
                } else {
                    let _ = tx_si.send(AppEvent::ReopenFromOs);
                }
                ctx_si.request_repaint();
            });
        }

        // Load ONNX model once into memory (stays resident for instant captures!)
        if let Some(p) = find_default_model() {
            let tx_m = app.tx.clone();
            let ctx_m = cc.egui_ctx.clone();
            std::thread::spawn(move || {
                let res = MaskerEngine::from_file(&p)
                    .map(Arc::new)
                    .map_err(|e| format!("{e:#}"));
                let _ = tx_m.send(AppEvent::ModelLoaded(res));
                ctx_m.request_repaint();
            });
        } else {
            app.model_err = Some("未找到 yolox_tiny_masker.onnx".into());
        }

        // Optional startup modes
        if let Some(arg) = cli_arg {
            if arg == "--tray" {
                app.hide_to_tray(&cc.egui_ctx);
            } else if arg == "--demo-banner" {
                app.pending_demo_banner = true;
            } else {
                let p = PathBuf::from(&arg);
                if p.is_file() {
                    app.import_image_file(p, &cc.egui_ctx, true);
                }
            }
        }

        app
    }

    fn toast(&mut self, msg: impl Into<String>) {
        self.toast = Some((msg.into(), Instant::now()));
    }

    fn update_hotkey(&mut self, new_spec: String) {
        let Some(mgr) = &self.hotkey_mgr else {
            self.hotkey_err = Some("快捷键管理器不可用".into());
            return;
        };
        let parsed = match parse_hotkey(&new_spec) {
            Ok(hk) => hk,
            Err(e) => {
                self.hotkey_err = Some(format!("{e}"));
                return;
            }
        };
        if let Some(old) = self.active_hotkey.take() {
            let _ = mgr.unregister(old);
        }
        match mgr.register(parsed) {
            Ok(()) => {
                self.active_hotkey = Some(parsed);
                self.cfg.hotkey = new_spec.clone();
                self.cfg.save();
                self.hotkey_err = None;
                self.toast(format!("截图快捷键已设为 {new_spec}"));
            }
            Err(e) => {
                self.hotkey_err = Some(format!("已被其他软件占用: {e}"));
            }
        }
    }

    // -----------------------------------------------------------------------
    // Viewport Surface Transitions
    // -----------------------------------------------------------------------

    fn hide_to_tray(&mut self, ctx: &egui::Context) {
        self.surface = SurfaceMode::Hidden;
        self.snip = None;
        self.banner = None;
        ctx.send_viewport_cmd(ViewportCommand::Fullscreen(false));
        ctx.send_viewport_cmd(ViewportCommand::WindowLevel(WindowLevel::Normal));
        ctx.send_viewport_cmd(ViewportCommand::Visible(false));
    }

    fn show_normal_window(&mut self, ctx: &egui::Context, target: SurfaceMode) {
        self.surface = target;
        self.snip = None;
        self.snip_pending = false;
        self.banner = None;
        ctx.send_viewport_cmd(ViewportCommand::Fullscreen(false));
        ctx.send_viewport_cmd(ViewportCommand::Decorations(true));
        ctx.send_viewport_cmd(ViewportCommand::WindowLevel(WindowLevel::Normal));
        ctx.send_viewport_cmd(ViewportCommand::InnerSize(Vec2::from(MAIN_WIN_SIZE)));
        let cx = ((self.last_screen_size.0 - MAIN_WIN_SIZE[0]) * 0.5).max(40.0);
        let cy = ((self.last_screen_size.1 - MAIN_WIN_SIZE[1]) * 0.5).max(40.0);
        ctx.send_viewport_cmd(ViewportCommand::OuterPosition(Pos2::new(cx, cy)));
        ctx.send_viewport_cmd(ViewportCommand::Visible(true));
        ctx.send_viewport_cmd(ViewportCommand::Focus);
        platform::activate_app_foreground();
        if target == SurfaceMode::Editor {
            self.fit_next = true;
        }
    }

    fn begin_snip(&mut self, ctx: &egui::Context) {
        if self.surface == SurfaceMode::Snipping || self.snip_pending {
            return;
        }
        self.snip_pending = true;
        self.return_to_tray_after_snip =
            matches!(self.surface, SurfaceMode::Hidden | SurfaceMode::Banner);
        // Hide our own window before grabbing screen pixels so we don't capture ourselves
        ctx.send_viewport_cmd(ViewportCommand::Fullscreen(false));
        ctx.send_viewport_cmd(ViewportCommand::Visible(false));
        let tx = self.tx.clone();
        let ctx_c = ctx.clone();
        std::thread::spawn(move || {
            // Wait for Windows DWM / macOS WindowServer to finish hiding our window
            std::thread::sleep(Duration::from_millis(180));
            let res = capture_primary_screen().map_err(|e| format!("{e:#}"));
            let _ = tx.send(AppEvent::ScreenCaptured(res));
            ctx_c.request_repaint();
        });
    }

    fn enter_snip_overlay(&mut self, ctx: &egui::Context, cap: ScreenCapture) {
        self.snip_pending = false;
        self.last_screen_size = (cap.logical_w, cap.logical_h);
        let (lx, ly, lw, lh) = (cap.logical_x, cap.logical_y, cap.logical_w, cap.logical_h);
        let (w, h) = cap.image.dimensions();
        let ci = ColorImage::from_rgba_unmultiplied([w as usize, h as usize], cap.image.as_raw());
        let tex = ctx.load_texture("snip_screen", ci, TextureOptions::LINEAR);
        self.snip = Some(SnipState {
            capture: cap,
            tex: Some(tex),
            drag_start: None,
            drag_cur: None,
            reassert_frames: 6,
        });
        self.surface = SurfaceMode::Snipping;
        self.banner = None;
        // Use a true borderless monitor-spanning AlwaysOnTop overlay instead of OS Fullscreen(true),
        // preventing both Win32 hidden->fullscreen style races (embedded 840x640 snip) and macOS Spaces lag.
        ctx.send_viewport_cmd(ViewportCommand::Maximized(false));
        ctx.send_viewport_cmd(ViewportCommand::Fullscreen(false));
        ctx.send_viewport_cmd(ViewportCommand::Decorations(false));
        ctx.send_viewport_cmd(ViewportCommand::WindowLevel(WindowLevel::AlwaysOnTop));
        ctx.send_viewport_cmd(ViewportCommand::OuterPosition(Pos2::new(lx, ly)));
        ctx.send_viewport_cmd(ViewportCommand::InnerSize(Vec2::new(lw, lh)));
        ctx.send_viewport_cmd(ViewportCommand::Visible(true));
        ctx.send_viewport_cmd(ViewportCommand::Focus);
        platform::activate_app_foreground();
    }

    fn enter_banner(
        &mut self,
        ctx: &egui::Context,
        meta: HistoryMeta,
        masked_rgba: RgbaImage,
        copied: bool,
    ) {
        let thumb = make_thumbnail(&masked_rgba, 520);
        let (tw, th) = thumb.dimensions();
        let ci = ColorImage::from_rgba_unmultiplied([tw as usize, th as usize], thumb.as_raw());
        let tex = ctx.load_texture("banner_thumb", ci, TextureOptions::LINEAR);

        let (sw, sh) = self.last_screen_size;
        self.banner = Some(BannerState {
            meta,
            thumb_tex: Some(tex),
            shown_at: Instant::now(),
            copied,
        });
        self.surface = SurfaceMode::Banner;
        self.snip = None;

        let bx = (sw - BANNER_SIZE[0] - 20.0).max(20.0);
        let by = (sh - BANNER_SIZE[1] - 62.0).max(20.0);
        ctx.send_viewport_cmd(ViewportCommand::Fullscreen(false));
        ctx.send_viewport_cmd(ViewportCommand::Decorations(false));
        ctx.send_viewport_cmd(ViewportCommand::WindowLevel(WindowLevel::AlwaysOnTop));
        ctx.send_viewport_cmd(ViewportCommand::InnerSize(Vec2::from(BANNER_SIZE)));
        ctx.send_viewport_cmd(ViewportCommand::OuterPosition(Pos2::new(bx, by)));
        ctx.send_viewport_cmd(ViewportCommand::Visible(true));
    }

    // -----------------------------------------------------------------------
    // Detection, Persistence, Clipboard
    // -----------------------------------------------------------------------

    fn process_new_rgba(
        &mut self,
        orig: RgbaImage,
        source_label: String,
        open_editor_directly: bool,
        ctx: &egui::Context,
    ) {
        let Some(engine) = self.engine.clone() else {
            self.pending_jobs
                .push((orig, source_label, open_editor_directly));
            self.toast("加载中…");
            return;
        };
        let style = self.cfg.style.clone();
        let conf_thr = self.cfg.conf_threshold;
        let det_cfg = DetectConfig {
            slice_tall: self.cfg.slice_tall,
            ..DetectConfig::default()
        };
        let auto_copy = self.cfg.auto_copy_on_capture;
        let history = self.history.clone();
        let tx = self.tx.clone();
        let ctx_c = ctx.clone();

        std::thread::spawn(move || {
            let res: Result<(HistoryMeta, RgbaImage, bool)> = (|| {
                let dyn_img = DynamicImage::ImageRgba8(orig.clone());
                let (boxes, ms) = engine.detect(&dyn_img, &det_cfg)?;
                let masked = apply_masks(&orig, &boxes, conf_thr, &style);
                let copied = if auto_copy {
                    copy_rgba_to_clipboard(&masked).is_ok()
                } else {
                    false
                };
                let meta = history.save_new(
                    &orig,
                    &masked,
                    boxes,
                    style,
                    conf_thr,
                    ms,
                    source_label,
                )?;
                Ok((meta, masked, copied))
            })();

            match res {
                Ok((meta, masked_rgba, copied)) => {
                    let _ = tx.send(AppEvent::CaptureProcessed {
                        meta,
                        masked_rgba,
                        copied,
                        open_editor_directly,
                    });
                }
                Err(e) => {
                    let _ = tx.send(AppEvent::ProcessFailed(format!("{e:#}")));
                }
            }
            ctx_c.request_repaint();
        });
    }

    fn import_image_file(&mut self, path: PathBuf, ctx: &egui::Context, open_editor: bool) {
        match image::open(&path) {
            Ok(img) => {
                let name = path
                    .file_name()
                    .unwrap_or_default()
                    .to_string_lossy()
                    .to_string();
                self.process_new_rgba(img.to_rgba8(), name, open_editor, ctx);
            }
            Err(_) => self.toast("无法读取该图片"),
        }
    }

    fn paste_clipboard(&mut self, ctx: &egui::Context) {
        match arboard::Clipboard::new().and_then(|mut cb| cb.get_image()) {
            Ok(data) => {
                if let Some(rgba) = RgbaImage::from_raw(
                    data.width as u32,
                    data.height as u32,
                    data.bytes.into_owned(),
                ) {
                    self.process_new_rgba(rgba, "剪贴板粘贴".into(), true, ctx);
                } else {
                    self.toast("剪贴板图片格式不支持");
                }
            }
            Err(_) => self.toast("剪贴板中没有图片"),
        }
    }

    fn open_history_in_editor(&mut self, meta: &HistoryMeta, ctx: &egui::Context) {
        let Ok(orig) = self.history.load_orig(&meta.id) else {
            self.toast("无法读取历史原图");
            return;
        };
        let (w, h) = orig.dimensions();
        let ci = ColorImage::from_rgba_unmultiplied([w as usize, h as usize], orig.as_raw());
        self.orig_tex = Some(ctx.load_texture("orig_img", ci, TextureOptions::LINEAR));
        self.orig_rgba = Some(orig);
        self.masked_rgba = None;
        self.masked_tex = None;
        self.editing_id = Some(meta.id.clone());
        self.boxes = meta.boxes.clone();
        self.cfg.style = meta.style.clone();
        self.cfg.conf_threshold = meta.conf_threshold;
        self.undo_stack.clear();
        self.preview_dirty = true;
        self.editor_needs_persist = false;
        self.show_editor_settings = false;
        self.show_normal_window(ctx, SurfaceMode::Editor);
    }

    fn sync_editor_preview_and_persist(&mut self, ctx: &egui::Context) {
        if !self.preview_dirty && self.masked_tex.is_some() {
            return;
        }
        let Some(orig) = &self.orig_rgba else {
            return;
        };
        let masked = apply_masks(orig, &self.boxes, self.cfg.conf_threshold, &self.cfg.style);
        let (w, h) = masked.dimensions();
        let ci = ColorImage::from_rgba_unmultiplied([w as usize, h as usize], masked.as_raw());
        self.masked_tex = Some(ctx.load_texture("masked_img", ci, TextureOptions::LINEAR));

        if self.editor_needs_persist {
            if let Some(id) = self.editing_id.clone() {
                if let Ok(updated) = self.history.update(
                    &id,
                    &masked,
                    &self.boxes,
                    &self.cfg.style,
                    self.cfg.conf_threshold,
                ) {
                    if let Some(slot) = self.history_items.iter_mut().find(|m| m.id == id) {
                        *slot = updated;
                    }
                    // Refresh cached gallery thumbnail
                    let thumb = make_thumbnail(&masked, 320);
                    let (tw, th) = thumb.dimensions();
                    let tci =
                        ColorImage::from_rgba_unmultiplied([tw as usize, th as usize], thumb.as_raw());
                    self.thumb_cache.insert(
                        id,
                        ctx.load_texture("thumb_updated", tci, TextureOptions::LINEAR),
                    );
                }
            }
            if self.cfg.auto_copy_on_edit {
                let _ = copy_rgba_to_clipboard(&masked);
            }
            self.editor_needs_persist = false;
        }

        self.masked_rgba = Some(masked);
        self.preview_dirty = false;
    }

    fn push_undo(&mut self) {
        self.undo_stack.push(self.boxes.clone());
        if self.undo_stack.len() > 25 {
            self.undo_stack.remove(0);
        }
    }

    fn undo(&mut self) {
        if let Some(prev) = self.undo_stack.pop() {
            self.boxes = prev;
            self.preview_dirty = true;
            self.editor_needs_persist = true;
        }
    }

    fn mark_editor_changed(&mut self) {
        self.preview_dirty = true;
        self.editor_needs_persist = true;
        self.cfg.save();
    }

    fn copy_editor_clipboard(&mut self, ctx: &egui::Context) {
        self.sync_editor_preview_and_persist(ctx);
        if let Some(rgba) = &self.masked_rgba {
            match copy_rgba_to_clipboard(rgba) {
                Ok(_) => self.toast("✓ 已复制"),
                Err(_) => self.toast("复制失败"),
            }
        }
    }

    fn save_editor_file(&mut self, ctx: &egui::Context) {
        self.sync_editor_preview_and_persist(ctx);
        let Some(rgba) = &self.masked_rgba else {
            return;
        };
        if let Some(save_path) = rfd::FileDialog::new()
            .set_file_name("screenshot_masked.png")
            .add_filter("PNG", &["png"])
            .add_filter("JPEG", &["jpg", "jpeg"])
            .save_file()
        {
            match save_rgba_to_path(rgba, &save_path) {
                Ok(_) => self.toast("✓ 已保存"),
                Err(_) => self.toast("保存失败"),
            }
        }
    }

    fn poll_events(&mut self, ctx: &egui::Context) {
        while let Ok(ev) = self.rx.try_recv() {
            match ev {
                AppEvent::ModelLoaded(res) => match res {
                    Ok(eng) => {
                        self.engine = Some(eng);
                        self.model_ready = true;
                        self.model_err = None;
                        let queued: Vec<_> = self.pending_jobs.drain(..).collect();
                        for (orig, label, open_ed) in queued {
                            self.process_new_rgba(orig, label, open_ed, ctx);
                        }
                    }
                    Err(e) => self.model_err = Some(e),
                },
                AppEvent::TriggerSnip => {
                    self.begin_snip(ctx);
                }
                AppEvent::OpenGallery => {
                    self.show_normal_window(ctx, SurfaceMode::Gallery);
                }
                AppEvent::ReopenFromOs => {
                    if !self.snip_pending && self.surface != SurfaceMode::Snipping {
                        if matches!(self.surface, SurfaceMode::Hidden | SurfaceMode::Banner) {
                            self.show_normal_window(ctx, SurfaceMode::Gallery);
                        } else {
                            ctx.send_viewport_cmd(ViewportCommand::Visible(true));
                            ctx.send_viewport_cmd(ViewportCommand::Focus);
                            platform::activate_app_foreground();
                        }
                    }
                }
                AppEvent::OpenFile(p) => {
                    if p.is_file() {
                        self.import_image_file(p, ctx, true);
                    } else {
                        self.show_normal_window(ctx, SurfaceMode::Gallery);
                    }
                }
                AppEvent::OpenBatch => {
                    self.show_batch = true;
                    if matches!(self.surface, SurfaceMode::Hidden | SurfaceMode::Banner) {
                        self.show_normal_window(ctx, SurfaceMode::Gallery);
                    }
                }
                AppEvent::QuitApp => {
                    self.quitting = true;
                    ctx.send_viewport_cmd(ViewportCommand::Close);
                }
                AppEvent::ScreenCaptured(res) => match res {
                    Ok(cap) => self.enter_snip_overlay(ctx, cap),
                    Err(e) => {
                        self.snip_pending = false;
                        self.show_normal_window(ctx, SurfaceMode::Gallery);
                        self.toast(format!("截屏失败: {e}"));
                    }
                },
                AppEvent::CaptureProcessed {
                    meta,
                    masked_rgba,
                    copied,
                    open_editor_directly,
                } => {
                    // Insert at top of history & cache thumbnail
                    let thumb = make_thumbnail(&masked_rgba, 320);
                    let (tw, th) = thumb.dimensions();
                    let tci =
                        ColorImage::from_rgba_unmultiplied([tw as usize, th as usize], thumb.as_raw());
                    self.thumb_cache.insert(
                        meta.id.clone(),
                        ctx.load_texture(format!("th_{}", meta.id), tci, TextureOptions::LINEAR),
                    );
                    self.history_items.retain(|m| m.id != meta.id);
                    self.history_items.insert(0, meta.clone());

                    if open_editor_directly {
                        self.open_history_in_editor(&meta, ctx);
                        if copied {
                            self.toast("✓ 已复制");
                        }
                    } else {
                        self.enter_banner(ctx, meta, masked_rgba, copied);
                    }
                }
                AppEvent::ProcessFailed(msg) => {
                    self.toast(format!("处理失败: {msg}"));
                }
                AppEvent::BatchProgress { index, status } => {
                    if let Some(it) = self.batch_items.get_mut(index) {
                        if matches!(status, BatchItemStatus::Done(_) | BatchItemStatus::Failed) {
                            self.batch_done += 1;
                        }
                        it.status = status;
                    }
                }
                AppEvent::BatchItemSaved { meta, masked_rgba } => {
                    let thumb = make_thumbnail(&masked_rgba, 320);
                    let (tw, th) = thumb.dimensions();
                    let tci = ColorImage::from_rgba_unmultiplied(
                        [tw as usize, th as usize],
                        thumb.as_raw(),
                    );
                    self.thumb_cache.insert(
                        meta.id.clone(),
                        ctx.load_texture(format!("th_{}", meta.id), tci, TextureOptions::LINEAR),
                    );
                    self.history_items.retain(|m| m.id != meta.id);
                    self.history_items.insert(0, meta);
                }
                AppEvent::BatchDone {
                    batch_id,
                    total,
                    ok,
                    out_dir,
                } => {
                    self.batch_running = false;
                    self.batch_out_dir = Some(out_dir.clone());
                    if ok > 0 {
                        let filter = BatchFilter { batch_id, out_dir };
                        self.last_batch_filter = Some(filter.clone());
                        self.active_batch_filter = Some(filter);
                        self.show_batch = false;
                        if self.surface != SurfaceMode::Gallery {
                            self.show_normal_window(ctx, SurfaceMode::Gallery);
                        }
                    }
                    self.toast(format!("批量完成 ({ok}/{total})"));
                }
            }
        }
    }

    // -----------------------------------------------------------------------
    // 1. Fullscreen Region Snipping Overlay
    // -----------------------------------------------------------------------

    fn draw_snipping_overlay(&mut self, ui: &mut egui::Ui) {
        let ctx = ui.ctx().clone();
        let avail = ui.available_rect_before_wrap();

        // Esc or right-click cancels snipping
        let mut cancelled = ctx.input(|i| i.key_pressed(Key::Escape));

        let response = ui.allocate_rect(avail, Sense::click_and_drag());
        if response.clicked_by(egui::PointerButton::Secondary) {
            cancelled = true;
        }
        if cancelled {
            if self.return_to_tray_after_snip {
                self.hide_to_tray(&ctx);
            } else {
                self.show_normal_window(&ctx, SurfaceMode::Gallery);
            }
            return;
        }

        let mut finish_crop: Option<RgbaImage> = None;

        if let Some(snip) = &mut self.snip {
            // Guard against OS compositor lag when transitioning from a hidden normal window:
            // if the window stayed at the previous 840x640 size, re-assert full monitor geometry.
            if snip.reassert_frames > 0 {
                let target_w = snip.capture.logical_w;
                let target_h = snip.capture.logical_h;
                if avail.width() < target_w * 0.94 || avail.height() < target_h * 0.94 {
                    ctx.send_viewport_cmd(ViewportCommand::Decorations(false));
                    ctx.send_viewport_cmd(ViewportCommand::WindowLevel(WindowLevel::AlwaysOnTop));
                    ctx.send_viewport_cmd(ViewportCommand::OuterPosition(Pos2::new(
                        snip.capture.logical_x,
                        snip.capture.logical_y,
                    )));
                    ctx.send_viewport_cmd(ViewportCommand::InnerSize(Vec2::new(
                        target_w, target_h,
                    )));
                    ctx.send_viewport_cmd(ViewportCommand::Focus);
                    snip.reassert_frames -= 1;
                    ctx.request_repaint();
                } else {
                    snip.reassert_frames = 0;
                }
            }

            let painter = ui.painter_at(avail);
            if let Some(tex) = &snip.tex {
                painter.image(
                    tex.id(),
                    avail,
                    Rect::from_min_max(Pos2::ZERO, Pos2::new(1.0, 1.0)),
                    Color32::WHITE,
                );
            }

            if response.drag_started_by(egui::PointerButton::Primary) {
                snip.drag_start = response.interact_pointer_pos();
                snip.drag_cur = snip.drag_start;
            }
            if response.dragged_by(egui::PointerButton::Primary) {
                if let Some(p) = response.interact_pointer_pos() {
                    snip.drag_cur = Some(p);
                }
            }

            let scrim = Color32::from_rgba_unmultiplied(0, 0, 0, 96);
            ctx.set_cursor_icon(egui::CursorIcon::Crosshair);
            if let (Some(a), Some(b)) = (snip.drag_start, snip.drag_cur) {
                let sel = Rect::from_two_pos(a, b).intersect(avail);
                // 4 scrim bands around the crisp un-dimmed selection cutout
                painter.rect_filled(
                    Rect::from_min_max(avail.min, Pos2::new(avail.max.x, sel.min.y)),
                    0.0,
                    scrim,
                );
                painter.rect_filled(
                    Rect::from_min_max(Pos2::new(avail.min.x, sel.max.y), avail.max),
                    0.0,
                    scrim,
                );
                painter.rect_filled(
                    Rect::from_min_max(
                        Pos2::new(avail.min.x, sel.min.y),
                        Pos2::new(sel.min.x, sel.max.y),
                    ),
                    0.0,
                    scrim,
                );
                painter.rect_filled(
                    Rect::from_min_max(
                        Pos2::new(sel.max.x, sel.min.y),
                        Pos2::new(avail.max.x, sel.max.y),
                    ),
                    0.0,
                    scrim,
                );
                // WeChat-style crisp green selection frame + edge handle dots
                painter.rect_stroke(sel, 0.0, Stroke::new(2.0, WECHAT_GREEN), StrokeKind::Outside);
                let mx = (sel.min.x + sel.max.x) * 0.5;
                let my = (sel.min.y + sel.max.y) * 0.5;
                for pt in [
                    sel.left_top(),
                    Pos2::new(mx, sel.min.y),
                    sel.right_top(),
                    Pos2::new(sel.max.x, my),
                    sel.right_bottom(),
                    Pos2::new(mx, sel.max.y),
                    sel.left_bottom(),
                    Pos2::new(sel.min.x, my),
                ] {
                    painter.circle_filled(pt, 3.0, WECHAT_GREEN);
                }

                // Pure-number size readout (zero instructional text)
                let pw = (sel.width() * snip.capture.scale_factor).round() as u32;
                let ph = (sel.height() * snip.capture.scale_factor).round() as u32;
                let badge_pos = Pos2::new(sel.min.x, (sel.min.y - 24.0).max(6.0));
                painter.text(
                    badge_pos + Vec2::new(2.0, 10.0),
                    Align2::LEFT_CENTER,
                    format!("{pw} × {ph}"),
                    egui::FontId::proportional(12.5),
                    Color32::from_rgba_unmultiplied(255, 255, 255, 235),
                );
            } else {
                painter.rect_filled(avail, 0.0, scrim);
            }

            if response.drag_stopped_by(egui::PointerButton::Primary) {
                if let (Some(a), Some(b)) = (snip.drag_start.take(), snip.drag_cur.take()) {
                    let sel = Rect::from_two_pos(a, b).intersect(avail);
                    if sel.width() >= 12.0 && sel.height() >= 12.0 {
                        let (img_w, img_h) = snip.capture.image.dimensions();
                        let sx = img_w as f32 / avail.width().max(1.0);
                        let sy = img_h as f32 / avail.height().max(1.0);
                        let x1 = ((sel.min.x - avail.min.x) * sx).floor().clamp(0.0, (img_w - 1) as f32) as u32;
                        let y1 = ((sel.min.y - avail.min.y) * sy).floor().clamp(0.0, (img_h - 1) as f32) as u32;
                        let x2 = ((sel.max.x - avail.min.x) * sx).ceil().clamp((x1 + 1) as f32, img_w as f32) as u32;
                        let y2 = ((sel.max.y - avail.min.y) * sy).ceil().clamp((y1 + 1) as f32, img_h as f32) as u32;
                        finish_crop = Some(
                            imageops::crop_imm(&snip.capture.image, x1, y1, x2 - x1, y2 - y1)
                                .to_image(),
                        );
                    }
                }
            }
        }

        if let Some(cropped) = finish_crop {
            self.hide_to_tray(&ctx);
            self.process_new_rgba(cropped, "快捷截图".into(), false, &ctx);
        }
    }

    // -----------------------------------------------------------------------
    // 2. Post-Capture Minimal Pure-Icon Floating Banner (Bottom-Right)
    // -----------------------------------------------------------------------

    fn draw_banner(&mut self, ui: &mut egui::Ui) {
        let ctx = ui.ctx().clone();
        let avail = ui.available_rect_before_wrap();
        let hovered = ui.rect_contains_pointer(avail);

        let mut action_edit: Option<HistoryMeta> = None;
        let mut action_copy_id: Option<String> = None;
        let mut action_gallery = false;
        let mut action_dismiss = false;

        if let Some(banner) = &mut self.banner {
            let elapsed = banner.shown_at.elapsed().as_secs_f32();
            if hovered {
                banner.shown_at = Instant::now();
            } else if elapsed >= BANNER_AUTO_HIDE_SECS {
                action_dismiss = true;
            } else {
                ctx.request_repaint_after(Duration::from_millis(80));
            }

            let remain_frac = if hovered {
                1.0
            } else {
                (1.0 - elapsed / BANNER_AUTO_HIDE_SECS).clamp(0.0, 1.0)
            };

            egui::Frame::NONE
                .fill(BAR_BG)
                .corner_radius(CornerRadius::same(12))
                .stroke(Stroke::new(1.0, BAR_BORDER))
                .inner_margin(egui::Margin::symmetric(8, 8))
                .show(ui, |ui| {
                    let inner_w = avail.width() - 16.0;
                    let thumb_h = (avail.height() - 56.0).max(110.0);
                    ui.vertical(|ui| {
                        ui.spacing_mut().item_spacing.y = 6.0;

                        // Generous top preview thumbnail (click to edit directly)
                        let (thumb_box, thumb_resp) =
                            ui.allocate_exact_size(Vec2::new(inner_w, thumb_h), Sense::click());
                        ui.painter().rect_filled(
                            thumb_box,
                            CornerRadius::same(8),
                            Color32::from_rgb(22, 24, 28),
                        );
                        if let Some(tex) = &banner.thumb_tex {
                            let ts = tex.resolution_vec2();
                            let pad_box = thumb_box.shrink(2.0);
                            let scale = (pad_box.width() / ts.x).min(pad_box.height() / ts.y);
                            let draw_rect = Rect::from_center_size(pad_box.center(), ts * scale);
                            ui.painter().image(
                                tex.id(),
                                draw_rect,
                                Rect::from_min_max(Pos2::ZERO, Pos2::new(1.0, 1.0)),
                                Color32::WHITE,
                            );
                        }
                        if banner.copied {
                            let dot = Pos2::new(thumb_box.max.x - 13.0, thumb_box.max.y - 13.0);
                            ui.painter().circle_filled(dot, 9.0, WECHAT_GREEN);
                            paint_icon(ui.painter(), dot, 12.0, Icon::Check, Color32::WHITE);
                        }
                        if thumb_resp.on_hover_text("编辑").clicked() {
                            action_edit = Some(banner.meta.clone());
                        }

                        // Compact bottom pure-icon action row
                        let btn_sz = 32.0;
                        let gap = 14.0;
                        let row_w = btn_sz * 4.0 + gap * 3.0;
                        ui.horizontal(|ui| {
                            ui.add_space(((inner_w - row_w) * 0.5).max(0.0));
                            ui.spacing_mut().item_spacing.x = gap;
                            if icon_button(
                                ui,
                                Icon::Edit,
                                btn_sz,
                                BAR_ICON,
                                BAR_HOVER,
                                None,
                                "补码 / 微调",
                            )
                            .clicked()
                            {
                                action_edit = Some(banner.meta.clone());
                            }
                            if icon_button(
                                ui,
                                Icon::Copy,
                                btn_sz,
                                BAR_ICON,
                                BAR_HOVER,
                                None,
                                "复制",
                            )
                            .clicked()
                            {
                                action_copy_id = Some(banner.meta.id.clone());
                            }
                            if icon_button(
                                ui,
                                Icon::Gallery,
                                btn_sz,
                                BAR_ICON,
                                BAR_HOVER,
                                None,
                                "图库",
                            )
                            .clicked()
                            {
                                action_gallery = true;
                            }
                            if icon_button(
                                ui,
                                Icon::Close,
                                btn_sz,
                                DANGER,
                                BAR_HOVER,
                                None,
                                "关闭",
                            )
                            .clicked()
                            {
                                action_dismiss = true;
                            }
                        });
                    });
                });

            // Hairline auto-dismiss indicator along bottom edge
            let prog_w = (avail.width() - 20.0) * remain_frac;
            if prog_w > 1.0 {
                let py = avail.max.y - 2.0;
                ui.painter().line_segment(
                    [Pos2::new(avail.min.x + 10.0, py), Pos2::new(avail.min.x + 10.0 + prog_w, py)],
                    Stroke::new(2.0, Color32::from_rgba_unmultiplied(7, 193, 96, 175)),
                );
            }
        }

        if let Some(id) = action_copy_id {
            if let Ok(im) = self.history.load_masked(&id) {
                if copy_rgba_to_clipboard(&im).is_ok() {
                    if let Some(b) = &mut self.banner {
                        b.copied = true;
                        b.shown_at = Instant::now();
                    }
                }
            }
        }
        if let Some(meta) = action_edit {
            self.open_history_in_editor(&meta, &ctx);
        } else if action_gallery {
            self.show_normal_window(&ctx, SurfaceMode::Gallery);
        } else if action_dismiss {
            self.hide_to_tray(&ctx);
        }
    }

    // -----------------------------------------------------------------------
    // 3. Minimal Pure-Icon History Gallery
    // -----------------------------------------------------------------------

    fn draw_gallery(&mut self, ui: &mut egui::Ui) {
        let ctx = ui.ctx().clone();

        // Slim pure-icon top bar (zero verbose text)
        egui::Panel::top("gallery_top")
            .exact_size(46.0)
            .frame(
                egui::Frame::NONE
                    .fill(CANVAS_BG)
                    .inner_margin(egui::Margin::symmetric(14, 6)),
            )
            .show(ui, |ui| {
                ui.horizontal_centered(|ui| {
                    ui.spacing_mut().item_spacing.x = 4.0;

                    // Snip button: crisp icon + tiny keycap
                    let snip_btn = ui.add(
                        egui::Button::new(
                            egui::RichText::new(format!("  {}", self.cfg.hotkey))
                                .size(12.0)
                                .color(Color32::WHITE),
                        )
                        .fill(ACCENT)
                        .stroke(Stroke::NONE)
                        .corner_radius(CornerRadius::same(8))
                        .min_size(Vec2::new(76.0, 30.0)),
                    );
                    paint_icon(
                        ui.painter(),
                        Pos2::new(snip_btn.rect.min.x + 15.0, snip_btn.rect.center().y),
                        14.0,
                        Icon::Scissors,
                        Color32::WHITE,
                    );
                    if snip_btn.on_hover_text("截图打码").clicked() {
                        self.begin_snip(&ctx);
                    }

                    if icon_button(
                        ui,
                        Icon::Clipboard,
                        32.0,
                        INK,
                        SURFACE_SUBTLE,
                        None,
                        "粘贴 (Ctrl+V)",
                    )
                    .clicked()
                    {
                        self.paste_clipboard(&ctx);
                    }
                    if icon_button(
                        ui,
                        Icon::Plus,
                        32.0,
                        INK,
                        SURFACE_SUBTLE,
                        None,
                        "打开图片 (Ctrl+O)",
                    )
                    .clicked()
                    {
                        if let Some(p) = pick_single_image() {
                            self.import_image_file(p, &ctx, true);
                        }
                    }
                    if icon_button(
                        ui,
                        Icon::Layers,
                        32.0,
                        if self.show_batch { WECHAT_GREEN } else { INK },
                        SURFACE_SUBTLE,
                        self.show_batch.then_some(SURFACE_SUBTLE),
                        "批量打码",
                    )
                    .clicked()
                    {
                        self.show_batch = !self.show_batch;
                    }

                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        if icon_button(
                            ui,
                            Icon::Gear,
                            32.0,
                            if self.show_app_settings { WECHAT_GREEN } else { INK },
                            SURFACE_SUBTLE,
                            self.show_app_settings.then_some(SURFACE_SUBTLE),
                            "设置",
                        )
                        .clicked()
                        {
                            self.show_app_settings = !self.show_app_settings;
                            self.recording_hotkey = false;
                        }

                        if let Some((msg, t)) = &self.toast {
                            if t.elapsed().as_secs_f32() < 1.8 {
                                ui.label(
                                    egui::RichText::new(msg)
                                        .size(12.0)
                                        .color(WECHAT_GREEN),
                                );
                            }
                        } else if let Some(err) = &self.model_err {
                            ui.label(egui::RichText::new(err).size(11.5).color(DANGER));
                        } else {
                            // Subtle 7px status dot (green = ready, gray = loading)
                            let (dot_r, dot_resp) =
                                ui.allocate_exact_size(Vec2::splat(16.0), Sense::hover());
                            ui.painter().circle_filled(
                                dot_r.center(),
                                3.5,
                                if self.model_ready { WECHAT_GREEN } else { INK_MUTED },
                            );
                            dot_resp.on_hover_text(if self.model_ready {
                                "就绪"
                            } else {
                                "加载中…"
                            });
                        }
                    });
                });
            });

        egui::CentralPanel::default()
            .frame(
                egui::Frame::NONE
                    .fill(CANVAS_BG)
                    .inner_margin(egui::Margin::symmetric(14, 4)),
            )
            .show(ui, |ui| {
                if self.history_items.is_empty() {
                    let avail = ui.available_rect_before_wrap();
                    let hovering = ctx.input(|i| !i.raw.hovered_files.is_empty());
                    let card = Rect::from_center_size(avail.center(), Vec2::new(220.0, 150.0));
                    let resp = ui.allocate_rect(card, Sense::click());
                    ui.painter().rect(
                        card,
                        CornerRadius::same(16),
                        SURFACE,
                        Stroke::new(
                            if hovering || resp.hovered() { 1.6 } else { 1.0 },
                            if hovering {
                                WECHAT_GREEN
                            } else if resp.hovered() {
                                INK_MUTED
                            } else {
                                BORDER
                            },
                        ),
                        StrokeKind::Inside,
                    );
                    let icon_c = Pos2::new(card.center().x, card.center().y - 14.0);
                    ui.painter()
                        .circle_filled(icon_c, 24.0, SURFACE_SUBTLE);
                    paint_icon(ui.painter(), icon_c, 22.0, Icon::Scissors, INK);
                    ui.painter().text(
                        Pos2::new(card.center().x, card.center().y + 32.0),
                        Align2::CENTER_CENTER,
                        &self.cfg.hotkey,
                        egui::FontId::proportional(13.5),
                        INK_MUTED,
                    );
                    if resp.on_hover_text("截图或拖入图片").clicked() {
                        self.begin_snip(&ctx);
                    }
                    return;
                }

                // Pure thumbnail grid — reuses Gallery for both All history and current Batch preview
                let mut open_item: Option<HistoryMeta> = None;
                let mut copy_id: Option<String> = None;
                let mut delete_id: Option<String> = None;
                let mut clear_filter = false;
                let mut activate_last_batch = false;

                if let Some(bf) = self.active_batch_filter.clone().or_else(|| self.last_batch_filter.clone()) {
                    let batch_count = self
                        .history_items
                        .iter()
                        .filter(|m| m.batch_id.as_deref() == Some(bf.batch_id.as_str()))
                        .count();
                    if batch_count > 0 {
                        let viewing_batch = self
                            .active_batch_filter
                            .as_ref()
                            .map(|a| a.batch_id == bf.batch_id)
                            .unwrap_or(false);
                        ui.horizontal(|ui| {
                            ui.spacing_mut().item_spacing.x = 6.0;
                            if segment_pill(ui, "全部", !viewing_batch).clicked() && viewing_batch {
                                clear_filter = true;
                            }
                            if segment_pill(ui, &format!("本批 ({batch_count})"), viewing_batch)
                                .clicked()
                                && !viewing_batch
                            {
                                activate_last_batch = true;
                            }
                            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                                if viewing_batch && ghost_pill_button(ui, "返回全部").clicked() {
                                    clear_filter = true;
                                }
                                if bf.out_dir.exists()
                                    && ghost_pill_button(ui, "打开输出目录").clicked()
                                {
                                    open_folder_in_os(&bf.out_dir);
                                }
                            });
                        });
                        ui.add_space(6.0);
                    } else if self.active_batch_filter.is_some() {
                        clear_filter = true;
                    }
                }
                if clear_filter {
                    self.active_batch_filter = None;
                } else if activate_last_batch {
                    self.active_batch_filter = self.last_batch_filter.clone();
                }

                let items: Vec<HistoryMeta> = match &self.active_batch_filter {
                    Some(bf) => self
                        .history_items
                        .iter()
                        .filter(|m| m.batch_id.as_deref() == Some(bf.batch_id.as_str()))
                        .cloned()
                        .collect(),
                    None => self.history_items.clone(),
                };
                let avail_w = ui.available_width();
                let gap = 10.0;
                let cols = ((avail_w + gap) / 230.0).floor().max(2.0) as usize;
                let card_w = (avail_w - gap * (cols as f32 - 1.0)) / cols as f32;

                egui::ScrollArea::vertical().show(ui, |ui| {
                    for chunk in items.chunks(cols) {
                        ui.horizontal(|ui| {
                            ui.spacing_mut().item_spacing.x = gap;
                            for meta in chunk {
                                if !self.thumb_cache.contains_key(&meta.id) {
                                    if let Ok(im) = self.history.load_masked(&meta.id) {
                                        let th = make_thumbnail(&im, 320);
                                        let (tw, th_h) = th.dimensions();
                                        let ci = ColorImage::from_rgba_unmultiplied(
                                            [tw as usize, th_h as usize],
                                            th.as_raw(),
                                        );
                                        self.thumb_cache.insert(
                                            meta.id.clone(),
                                            ctx.load_texture(
                                                format!("th_{}", meta.id),
                                                ci,
                                                TextureOptions::LINEAR,
                                            ),
                                        );
                                    }
                                }

                                let thumb_h = 162.0;
                                let (card_rect, card_resp) = ui.allocate_exact_size(
                                    Vec2::new(card_w, thumb_h),
                                    Sense::click(),
                                );
                                let is_card_hot = ui.rect_contains_pointer(card_rect);

                                ui.painter().rect(
                                    card_rect,
                                    CornerRadius::same(10),
                                    SURFACE,
                                    Stroke::new(
                                        1.0,
                                        if is_card_hot { INK_MUTED } else { BORDER },
                                    ),
                                    StrokeKind::Inside,
                                );

                                let inner = card_rect.shrink(6.0);
                                if let Some(tex) = self.thumb_cache.get(&meta.id) {
                                    let ts = tex.resolution_vec2();
                                    let s = (inner.width() / ts.x).min(inner.height() / ts.y);
                                    let draw_r = Rect::from_center_size(inner.center(), ts * s);
                                    ui.painter().image(
                                        tex.id(),
                                        draw_r,
                                        Rect::from_min_max(Pos2::ZERO, Pos2::new(1.0, 1.0)),
                                        Color32::WHITE,
                                    );
                                }

                                // Compact corner icon overlay on hover (zero text below cards)
                                let mut overlay_clicked = false;
                                if is_card_hot {
                                    let pill_w = 96.0;
                                    let pill_h = 30.0;
                                    let pill_rect = Rect::from_min_size(
                                        Pos2::new(
                                            card_rect.max.x - pill_w - 8.0,
                                            card_rect.max.y - pill_h - 8.0,
                                        ),
                                        Vec2::new(pill_w, pill_h),
                                    );
                                    ui.painter().rect_filled(
                                        pill_rect,
                                        CornerRadius::same(8),
                                        Color32::from_rgba_unmultiplied(35, 37, 41, 232),
                                    );
                                    ui.scope_builder(
                                        egui::UiBuilder::new().max_rect(pill_rect),
                                        |ui| {
                                            ui.horizontal_centered(|ui| {
                                                ui.add_space(4.0);
                                                ui.spacing_mut().item_spacing.x = 2.0;
                                                if icon_button(
                                                    ui,
                                                    Icon::Copy,
                                                    28.0,
                                                    WECHAT_GREEN,
                                                    BAR_HOVER,
                                                    None,
                                                    "复制",
                                                )
                                                .clicked()
                                                {
                                                    copy_id = Some(meta.id.clone());
                                                    overlay_clicked = true;
                                                }
                                                if icon_button(
                                                    ui,
                                                    Icon::Edit,
                                                    28.0,
                                                    BAR_ICON,
                                                    BAR_HOVER,
                                                    None,
                                                    "编辑",
                                                )
                                                .clicked()
                                                {
                                                    open_item = Some(meta.clone());
                                                    overlay_clicked = true;
                                                }
                                                if icon_button(
                                                    ui,
                                                    Icon::Trash,
                                                    28.0,
                                                    DANGER,
                                                    BAR_HOVER,
                                                    None,
                                                    "删除",
                                                )
                                                .clicked()
                                                {
                                                    delete_id = Some(meta.id.clone());
                                                    overlay_clicked = true;
                                                }
                                            });
                                        },
                                    );
                                }

                                if !overlay_clicked && card_resp.clicked() {
                                    open_item = Some(meta.clone());
                                }
                            }
                        });
                        ui.add_space(gap);
                    }
                });

                if let Some(meta) = open_item {
                    self.open_history_in_editor(&meta, &ctx);
                }
                if let Some(id) = copy_id {
                    if let Ok(im) = self.history.load_masked(&id) {
                        if copy_rgba_to_clipboard(&im).is_ok() {
                            self.toast("✓ 已复制");
                        }
                    }
                }
                if let Some(id) = delete_id {
                    self.history.delete(&id);
                    self.history_items.retain(|m| m.id != id);
                    self.thumb_cache.remove(&id);
                }
            });

        if self.show_app_settings {
            self.draw_app_settings_popover(&ctx);
        }
    }

    fn draw_app_settings_popover(&mut self, ctx: &egui::Context) {
        if self.recording_hotkey {
            let mut captured: Option<String> = None;
            let mut cancel = false;
            ctx.input(|i| {
                for ev in &i.events {
                    if let egui::Event::Key {
                        key,
                        pressed: true,
                        modifiers,
                        ..
                    } = ev
                    {
                        if *key == Key::Escape {
                            cancel = true;
                        } else if let Some(s) = egui_key_to_hotkey_str(*modifiers, *key) {
                            captured = Some(s);
                        }
                    }
                }
            });
            if cancel {
                self.recording_hotkey = false;
            } else if let Some(spec) = captured {
                self.recording_hotkey = false;
                self.update_hotkey(spec);
            }
        }

        egui::Area::new(egui::Id::unique("app_settings_popover"))
            .anchor(Align2::RIGHT_TOP, Vec2::new(-14.0, 48.0))
            .order(Order::Foreground)
            .show(ctx, |ui| {
                egui::Frame::NONE
                    .fill(SURFACE)
                    .corner_radius(CornerRadius::same(12))
                    .stroke(Stroke::new(1.0, BORDER))
                    .shadow(Shadow {
                        offset: [0, 8],
                        blur: 20,
                        spread: 0,
                        color: Color32::from_rgba_unmultiplied(15, 23, 42, 26),
                    })
                    .inner_margin(egui::Margin::same(12))
                    .show(ui, |ui| {
                        ui.set_width(236.0);
                        ui.spacing_mut().item_spacing.y = 8.0;

                        ui.horizontal(|ui| {
                            ui.label("快捷键");
                            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                                let label = if self.recording_hotkey {
                                    "请按键…".to_string()
                                } else {
                                    self.cfg.hotkey.clone()
                                };
                                if segment_pill(ui, &label, self.recording_hotkey).clicked() {
                                    self.recording_hotkey = !self.recording_hotkey;
                                }
                            });
                        });

                        if let Some(err) = &self.hotkey_err {
                            ui.label(egui::RichText::new(err).size(11.5).color(DANGER));
                        }

                        ui.horizontal(|ui| {
                            ui.label("样式");
                            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                                for (mode, ic, tip) in [
                                    (RedactMode::Solid, Icon::Solid, "纯色"),
                                    (RedactMode::Blur, Icon::Blur, "模糊"),
                                    (RedactMode::Frosted, Icon::Frosted, "毛玻璃"),
                                    (RedactMode::ColorBlock, Icon::ColorBlock, "大色块 (2×2原色)"),
                                    (RedactMode::Mosaic, Icon::Mosaic, "马赛克"),
                                ] {
                                    let active = self.cfg.style.mode == mode;
                                    if icon_button(
                                        ui,
                                        ic,
                                        28.0,
                                        if active { WECHAT_GREEN } else { INK_MUTED },
                                        SURFACE_SUBTLE,
                                        active.then_some(SURFACE_SUBTLE),
                                        tip,
                                    )
                                    .clicked()
                                    {
                                        self.cfg.style.mode = mode;
                                        self.cfg.save();
                                    }
                                }
                            });
                        });

                        if self.cfg.style.mode == RedactMode::Mosaic {
                            ui.horizontal(|ui| {
                                ui.label("粒度");
                                if ui
                                    .add(
                                        egui::Slider::new(&mut self.cfg.style.mosaic_size, 12..=56)
                                            .show_value(false),
                                    )
                                    .changed()
                                {
                                    self.cfg.save();
                                }
                            });
                            ui.horizontal(|ui| {
                                ui.label("灰度");
                                if ui
                                    .add(
                                        egui::Slider::new(&mut self.cfg.style.mosaic_gray, 0.0..=1.0)
                                            .show_value(false),
                                    )
                                    .changed()
                                {
                                    self.cfg.save();
                                }
                            });
                        } else if self.cfg.style.mode == RedactMode::ColorBlock {
                            ui.horizontal(|ui| {
                                ui.label("格数");
                                if ui
                                    .add(
                                        egui::Slider::new(&mut self.cfg.style.color_block_grid, 2..=4)
                                            .show_value(true),
                                    )
                                    .changed()
                                {
                                    self.cfg.save();
                                }
                            });
                        } else if matches!(self.cfg.style.mode, RedactMode::Frosted | RedactMode::Blur) {
                            ui.horizontal(|ui| {
                                ui.label("强度");
                                if ui
                                    .add(
                                        egui::Slider::new(&mut self.cfg.style.blur_sigma, 4.0..=24.0)
                                            .show_value(false),
                                    )
                                    .changed()
                                {
                                    self.cfg.save();
                                }
                            });
                        } else if self.cfg.style.mode == RedactMode::Solid {
                            ui.horizontal(|ui| {
                                ui.label("色值");
                                let mut rgb = [
                                    self.cfg.style.solid_color[0],
                                    self.cfg.style.solid_color[1],
                                    self.cfg.style.solid_color[2],
                                ];
                                if ui.color_edit_button_srgb(&mut rgb).changed() {
                                    self.cfg.style.solid_color = [rgb[0], rgb[1], rgb[2], 255];
                                    self.cfg.save();
                                }
                            });
                        }

                        ui.separator();
                        if ui
                            .checkbox(&mut self.cfg.auto_copy_on_capture, "截图自动复制")
                            .changed()
                        {
                            self.cfg.save();
                        }
                        if ui
                            .checkbox(&mut self.cfg.auto_copy_on_edit, "编辑自动复制")
                            .changed()
                        {
                            self.cfg.save();
                        }
                        if ui
                            .checkbox(&mut self.cfg.close_to_tray, "关闭常驻托盘")
                            .changed()
                        {
                            self.cfg.save();
                        }
                    });
            });
    }

    // -----------------------------------------------------------------------
    // 4. Minimal Full-Bleed Editor (Banner -> 微调 / Gallery -> 编辑)
    // -----------------------------------------------------------------------

    fn draw_editor(&mut self, ui: &mut egui::Ui) {
        let ctx = ui.ctx().clone();
        self.sync_editor_preview_and_persist(&ctx);

        let avail = ui.available_rect_before_wrap();
        let (img_w, img_h) = self
            .orig_rgba
            .as_ref()
            .map(|i| (i.width() as f32, i.height() as f32))
            .unwrap_or((1.0, 1.0));

        let safe_top = 52.0;
        let safe_bottom = 78.0;
        let safe_side = 28.0;
        if self.fit_next && avail.width() > 60.0 && avail.height() > 120.0 {
            let sx = (avail.width() - safe_side * 2.0) / img_w;
            let sy = (avail.height() - safe_top - safe_bottom) / img_h;
            self.zoom = sx.min(sy).clamp(0.1, 3.0);
            self.pan = Vec2::new(0.0, (safe_top - safe_bottom) * 0.35);
            self.fit_next = false;
        }

        let response = ui.allocate_rect(avail, Sense::click_and_drag());

        if response.hovered() {
            let scroll_y = ctx.input(|i| i.smooth_scroll_delta.y);
            if scroll_y.abs() > 0.1 {
                let factor = (1.0 + scroll_y * 0.0018).clamp(0.75, 1.35);
                self.zoom = (self.zoom * factor).clamp(0.1, 8.0);
            }
        }
        if response.dragged_by(egui::PointerButton::Middle)
            || response.dragged_by(egui::PointerButton::Secondary)
        {
            self.pan += response.drag_delta();
        }

        let display_size = Vec2::new(img_w * self.zoom, img_h * self.zoom);
        let img_rect = Rect::from_center_size(avail.center() + self.pan, display_size);

        let painter = ui.painter_at(avail);
        painter.rect_filled(avail, 0.0, CANVAS_BG);

        let shadow_rect = img_rect.expand2(Vec2::new(0.0, 1.0)).translate(Vec2::new(0.0, 4.0));
        painter.rect_filled(
            shadow_rect,
            CornerRadius::same(6),
            Color32::from_rgba_unmultiplied(15, 23, 42, 18),
        );

        let tex_opt = if self.peek_original {
            self.orig_tex.as_ref()
        } else {
            self.masked_tex.as_ref().or(self.orig_tex.as_ref())
        };
        if let Some(tex) = tex_opt {
            painter.image(
                tex.id(),
                img_rect,
                Rect::from_min_max(Pos2::ZERO, Pos2::new(1.0, 1.0)),
                Color32::WHITE,
            );
            painter.rect_stroke(
                img_rect,
                0.0,
                Stroke::new(1.0, Color32::from_rgba_unmultiplied(15, 23, 42, 22)),
                StrokeKind::Outside,
            );
        }

        let screen_to_img = |p: Pos2| -> Pos2 {
            Pos2::new(
                ((p.x - img_rect.min.x) / self.zoom).clamp(0.0, img_w),
                ((p.y - img_rect.min.y) / self.zoom).clamp(0.0, img_h),
            )
        };
        let img_to_screen = |x: f32, y: f32| -> Pos2 {
            Pos2::new(img_rect.min.x + x * self.zoom, img_rect.min.y + y * self.zoom)
        };

        let hovered_idx = response.hover_pos().and_then(|pp| {
            if !img_rect.contains(pp) {
                return None;
            }
            let ip = screen_to_img(pp);
            self.boxes
                .iter()
                .enumerate()
                .rev()
                .find(|(_, b)| {
                    (b.cls == MaskClass::Manual || b.score >= self.cfg.conf_threshold)
                        && ip.x >= b.rect[0] - 4.0
                        && ip.x <= b.rect[2] + 4.0
                        && ip.y >= b.rect[1] - 4.0
                        && ip.y <= b.rect[3] + 4.0
                })
                .map(|(i, _)| i)
        });

        // Clean image at rest — subtle outline only on hover
        if !self.peek_original {
            if let Some(idx) = hovered_idx {
                let b = &self.boxes[idx];
                let r = Rect::from_min_max(
                    img_to_screen(b.rect[0], b.rect[1]),
                    img_to_screen(b.rect[2], b.rect[3]),
                );
                let col = if !b.enabled {
                    Color32::from_rgb(156, 163, 175)
                } else if b.cls == MaskClass::Manual {
                    ACCENT_BLUE
                } else {
                    ACCENT_GREEN
                };
                painter.rect_stroke(r, 3.0, Stroke::new(1.8, col), StrokeKind::Outside);
                painter.rect_filled(
                    r,
                    3.0,
                    Color32::from_rgba_unmultiplied(col.r(), col.g(), col.b(), 26),
                );
            }
        }

        // Left-drag to draw a manual redaction box
        if response.drag_started_by(egui::PointerButton::Primary) {
            if let Some(p) = response.interact_pointer_pos() {
                if img_rect.contains(p) {
                    self.show_editor_settings = false;
                    self.drag_start_img = Some(screen_to_img(p));
                    self.drag_cur_img = self.drag_start_img;
                }
            }
        }
        if response.dragged_by(egui::PointerButton::Primary) && self.drag_start_img.is_some() {
            if let Some(p) = response.interact_pointer_pos() {
                self.drag_cur_img = Some(screen_to_img(p));
            }
        }
        if let (Some(a), Some(b)) = (self.drag_start_img, self.drag_cur_img) {
            let r = Rect::from_two_pos(img_to_screen(a.x, a.y), img_to_screen(b.x, b.y));
            painter.rect_stroke(r, 3.0, Stroke::new(1.8, ACCENT_BLUE), StrokeKind::Outside);
            painter.rect_filled(r, 3.0, Color32::from_rgba_unmultiplied(37, 99, 235, 32));
        }
        if response.drag_stopped_by(egui::PointerButton::Primary) {
            if let (Some(a), Some(b)) = (self.drag_start_img.take(), self.drag_cur_img.take()) {
                let (x1, x2) = (a.x.min(b.x), a.x.max(b.x));
                let (y1, y2) = (a.y.min(b.y), a.y.max(b.y));
                if (x2 - x1) >= 8.0 && (y2 - y1) >= 8.0 {
                    self.push_undo();
                    self.next_manual_id += 1;
                    self.boxes.push(MaskBox {
                        id: self.next_manual_id,
                        cls: MaskClass::Manual,
                        rect: [x1, y1, x2, y2],
                        score: 1.0,
                        enabled: true,
                    });
                    self.mark_editor_changed();
                }
            }
        }

        // Left-click toggles box ON/OFF
        if response.clicked_by(egui::PointerButton::Primary) {
            self.show_editor_settings = false;
            if let Some(idx) = hovered_idx {
                self.push_undo();
                self.boxes[idx].enabled = !self.boxes[idx].enabled;
                self.mark_editor_changed();
            }
        }

        // Right-click deletes manual box or disables auto box
        if response.clicked_by(egui::PointerButton::Secondary) {
            if let Some(idx) = hovered_idx {
                self.push_undo();
                if self.boxes[idx].cls == MaskClass::Manual {
                    self.boxes.remove(idx);
                } else {
                    self.boxes[idx].enabled = false;
                }
                self.mark_editor_changed();
            }
        }

        // Subtle toast top-right (2-3 chars max, fades in 1.6s)
        if let Some((msg, t)) = &self.toast {
            if t.elapsed().as_secs_f32() < 1.6 {
                let text = msg.clone();
                egui::Area::new(egui::Id::unique("ed_toast_pill"))
                    .anchor(Align2::RIGHT_TOP, Vec2::new(-14.0, 12.0))
                    .order(Order::Foreground)
                    .show(&ctx, |ui| {
                        egui::Frame::NONE
                            .fill(BAR_BG)
                            .corner_radius(CornerRadius::same(8))
                            .stroke(Stroke::new(1.0, BAR_BORDER))
                            .inner_margin(egui::Margin::symmetric(10, 5))
                            .show(ui, |ui| {
                                ui.label(
                                    egui::RichText::new(text)
                                        .size(12.0)
                                        .color(WECHAT_GREEN),
                                );
                            });
                    });
            }
        }

        // Single unified WeChat-style pure-icon floating bar (bottom center)
        egui::Area::new(egui::Id::unique("ed_bottom_pill"))
            .anchor(Align2::CENTER_BOTTOM, Vec2::new(0.0, -16.0))
            .order(Order::Foreground)
            .show(&ctx, |ui| {
                wechat_bar_frame().show(ui, |ui| {
                    ui.horizontal(|ui| {
                        ui.spacing_mut().item_spacing.x = 2.0;

                        if icon_button(ui, Icon::Back, 34.0, BAR_ICON, BAR_HOVER, None, "图库")
                            .clicked()
                        {
                            self.surface = SurfaceMode::Gallery;
                            self.show_editor_settings = false;
                        }
                        if icon_button(
                            ui,
                            Icon::Scissors,
                            34.0,
                            BAR_ICON,
                            BAR_HOVER,
                            None,
                            "截图",
                        )
                        .clicked()
                        {
                            self.begin_snip(&ctx);
                        }

                        bar_divider(ui);

                        // Redact modes: clicking active Mosaic/Blur/Solid toggles its tune bar
                        for (mode, ic, tip) in [
                            (RedactMode::Mosaic, Icon::Mosaic, "马赛克 (再点调粒度/灰度)"),
                            (RedactMode::ColorBlock, Icon::ColorBlock, "大色块 (2×2原色块，再点调格数)"),
                            (RedactMode::Frosted, Icon::Frosted, "毛玻璃 (再点调强度)"),
                            (RedactMode::Blur, Icon::Blur, "模糊"),
                            (RedactMode::Solid, Icon::Solid, "纯色 (再点选色盘)"),
                        ] {
                            let active = self.cfg.style.mode == mode;
                            if icon_button(
                                ui,
                                ic,
                                34.0,
                                if active { WECHAT_GREEN } else { BAR_ICON },
                                BAR_HOVER,
                                active.then_some(BAR_ACTIVE),
                                tip,
                            )
                            .clicked()
                            {
                                if active {
                                    self.show_editor_settings = !self.show_editor_settings;
                                } else {
                                    self.cfg.style.mode = mode;
                                    self.mark_editor_changed();
                                }
                            }
                        }

                        bar_divider(ui);

                        // Instant toggles: avatar / username / peek original / sliders
                        let av_on = self.cfg.style.mask_avatar;
                        if icon_button(
                            ui,
                            Icon::Avatar,
                            34.0,
                            if av_on { WECHAT_GREEN } else { BAR_ICON_DIM },
                            BAR_HOVER,
                            None,
                            "头像打码",
                        )
                        .clicked()
                        {
                            self.cfg.style.mask_avatar = !av_on;
                            self.mark_editor_changed();
                        }

                        let un_on = self.cfg.style.mask_username;
                        if icon_button(
                            ui,
                            Icon::Username,
                            34.0,
                            if un_on { WECHAT_GREEN } else { BAR_ICON_DIM },
                            BAR_HOVER,
                            None,
                            "用户名打码",
                        )
                        .clicked()
                        {
                            self.cfg.style.mask_username = !un_on;
                            self.mark_editor_changed();
                        }

                        let peek_resp = icon_button(
                            ui,
                            Icon::Eye,
                            34.0,
                            if self.peek_original {
                                WECHAT_GREEN
                            } else {
                                BAR_ICON
                            },
                            BAR_HOVER,
                            None,
                            "按住看原图 (Space)",
                        );
                        if peek_resp.is_pointer_button_down_on() {
                            self.peek_original = true;
                        }

                        if icon_button(
                            ui,
                            Icon::Sliders,
                            34.0,
                            if self.show_editor_settings {
                                WECHAT_GREEN
                            } else {
                                BAR_ICON
                            },
                            BAR_HOVER,
                            self.show_editor_settings.then_some(BAR_ACTIVE),
                            "粒度 / 灰度 / 灵敏度",
                        )
                        .clicked()
                        {
                            self.show_editor_settings = !self.show_editor_settings;
                        }

                        bar_divider(ui);

                        let can_undo = !self.undo_stack.is_empty();
                        if icon_button(
                            ui,
                            Icon::Undo,
                            34.0,
                            if can_undo { BAR_ICON } else { BAR_ICON_DIM },
                            BAR_HOVER,
                            None,
                            "撤销 (Ctrl+Z)",
                        )
                        .clicked()
                            && can_undo
                        {
                            self.undo();
                        }

                        if icon_button(
                            ui,
                            Icon::Save,
                            34.0,
                            BAR_ICON,
                            BAR_HOVER,
                            None,
                            "保存 (Ctrl+S)",
                        )
                        .clicked()
                        {
                            self.save_editor_file(&ctx);
                        }

                        if icon_button(
                            ui,
                            Icon::Copy,
                            34.0,
                            BAR_ICON,
                            BAR_HOVER,
                            None,
                            "复制 (Ctrl+C)",
                        )
                        .clicked()
                        {
                            self.copy_editor_clipboard(&ctx);
                        }

                        if icon_button(
                            ui,
                            Icon::Close,
                            34.0,
                            DANGER,
                            BAR_HOVER,
                            None,
                            "返回",
                        )
                        .clicked()
                        {
                            self.surface = SurfaceMode::Gallery;
                            self.show_editor_settings = false;
                        }

                        if icon_button(
                            ui,
                            Icon::Check,
                            34.0,
                            WECHAT_GREEN,
                            BAR_HOVER,
                            None,
                            "完成并复制",
                        )
                        .clicked()
                        {
                            self.copy_editor_clipboard(&ctx);
                            self.show_editor_settings = false;
                            if self.return_to_tray_after_snip {
                                self.hide_to_tray(&ctx);
                            } else {
                                self.surface = SurfaceMode::Gallery;
                            }
                        }
                    });
                });
            });

        if self.show_editor_settings {
            self.draw_editor_settings_popover(&ctx);
        }
    }

    fn draw_editor_settings_popover(&mut self, ctx: &egui::Context) {
        egui::Area::new(egui::Id::unique("ed_settings_popover"))
            .anchor(Align2::CENTER_BOTTOM, Vec2::new(0.0, -64.0))
            .order(Order::Foreground)
            .show(ctx, |ui| {
                wechat_bar_frame()
                    .inner_margin(egui::Margin::symmetric(12, 10))
                    .show(ui, |ui| {
                        ui.set_width(226.0);
                        ui.spacing_mut().item_spacing.y = 7.0;
                        ui.visuals_mut().override_text_color = Some(BAR_ICON);
                        ui.visuals_mut().widgets.inactive.bg_fill = Color32::from_rgb(56, 59, 66);
                        ui.visuals_mut().widgets.hovered.bg_fill = Color32::from_rgb(72, 76, 84);
                        ui.visuals_mut().widgets.active.bg_fill = WECHAT_GREEN;

                        match self.cfg.style.mode {
                            RedactMode::Mosaic => {
                                ui.horizontal(|ui| {
                                    ui.label(
                                        egui::RichText::new("粒度")
                                            .size(12.0)
                                            .color(BAR_ICON),
                                    );
                                    if ui
                                        .add(
                                            egui::Slider::new(
                                                &mut self.cfg.style.mosaic_size,
                                                12..=56,
                                            )
                                            .show_value(false),
                                        )
                                        .changed()
                                    {
                                        self.mark_editor_changed();
                                    }
                                    ui.label(
                                        egui::RichText::new(format!(
                                            "{}",
                                            self.cfg.style.mosaic_size
                                        ))
                                        .size(11.5)
                                        .color(BAR_ICON_DIM),
                                    );
                                });
                                ui.horizontal(|ui| {
                                    ui.label(
                                        egui::RichText::new("灰度")
                                            .size(12.0)
                                            .color(BAR_ICON),
                                    );
                                    if ui
                                        .add(
                                            egui::Slider::new(
                                                &mut self.cfg.style.mosaic_gray,
                                                0.0..=1.0,
                                            )
                                            .show_value(false),
                                        )
                                        .changed()
                                    {
                                        self.mark_editor_changed();
                                    }
                                    ui.label(
                                        egui::RichText::new(format!(
                                            "{}%",
                                            (self.cfg.style.mosaic_gray * 100.0).round() as u32
                                        ))
                                        .size(11.5)
                                        .color(BAR_ICON_DIM),
                                    );
                                });
                            }
                            RedactMode::ColorBlock => {
                                ui.horizontal(|ui| {
                                    ui.label(
                                        egui::RichText::new("格数")
                                            .size(12.0)
                                            .color(BAR_ICON),
                                    );
                                    if ui
                                        .add(
                                            egui::Slider::new(
                                                &mut self.cfg.style.color_block_grid,
                                                2..=4,
                                            )
                                            .show_value(false),
                                        )
                                        .changed()
                                    {
                                        self.mark_editor_changed();
                                    }
                                    ui.label(
                                        egui::RichText::new(format!(
                                            "{}×{}",
                                            self.cfg.style.color_block_grid,
                                            self.cfg.style.color_block_grid
                                        ))
                                        .size(11.5)
                                        .color(BAR_ICON_DIM),
                                    );
                                });
                            }
                            RedactMode::Frosted | RedactMode::Blur => {
                                ui.horizontal(|ui| {
                                    ui.label(
                                        egui::RichText::new("强度")
                                            .size(12.0)
                                            .color(BAR_ICON),
                                    );
                                    if ui
                                        .add(
                                            egui::Slider::new(
                                                &mut self.cfg.style.blur_sigma,
                                                4.0..=24.0,
                                            )
                                            .show_value(false),
                                        )
                                        .changed()
                                    {
                                        self.mark_editor_changed();
                                    }
                                });
                            }
                            RedactMode::Solid => {
                                ui.horizontal(|ui| {
                                    ui.label(
                                        egui::RichText::new("颜色")
                                            .size(12.0)
                                            .color(BAR_ICON),
                                    );
                                    ui.add_space(4.0);
                                    for col in [
                                        [22, 24, 28, 255],
                                        [130, 136, 146, 255],
                                        [236, 238, 242, 255],
                                        [7, 193, 96, 255],
                                        [59, 130, 246, 255],
                                    ] {
                                        let active = self.cfg.style.solid_color == col;
                                        let (r, resp) = ui.allocate_exact_size(
                                            Vec2::splat(20.0),
                                            Sense::click(),
                                        );
                                        ui.painter().circle_filled(
                                            r.center(),
                                            7.5,
                                            Color32::from_rgb(col[0], col[1], col[2]),
                                        );
                                        if active {
                                            ui.painter().circle_stroke(
                                                r.center(),
                                                9.5,
                                                Stroke::new(1.8, WECHAT_GREEN),
                                            );
                                        }
                                        if resp.clicked() {
                                            self.cfg.style.solid_color = col;
                                            self.mark_editor_changed();
                                        }
                                    }
                                    ui.add_space(4.0);
                                    let mut rgb = [
                                        self.cfg.style.solid_color[0],
                                        self.cfg.style.solid_color[1],
                                        self.cfg.style.solid_color[2],
                                    ];
                                    if ui
                                        .color_edit_button_srgb(&mut rgb)
                                        .on_hover_text("调色盘自定义色值")
                                        .changed()
                                    {
                                        self.cfg.style.solid_color = [rgb[0], rgb[1], rgb[2], 255];
                                        self.mark_editor_changed();
                                    }
                                });
                            }
                        }

                        ui.horizontal(|ui| {
                            ui.label(
                                egui::RichText::new("灵敏")
                                    .size(12.0)
                                    .color(BAR_ICON),
                            );
                            let mut sens = 1.0 - self.cfg.conf_threshold;
                            if ui
                                .add(egui::Slider::new(&mut sens, 0.25..=0.85).show_value(false))
                                .changed()
                            {
                                self.cfg.conf_threshold = (1.0 - sens).clamp(0.15, 0.75);
                                self.mark_editor_changed();
                            }
                            if icon_button(
                                ui,
                                Icon::Reset,
                                24.0,
                                BAR_ICON_DIM,
                                BAR_HOVER,
                                None,
                                "重置所有框",
                            )
                            .clicked()
                            {
                                self.push_undo();
                                self.boxes.retain(|b| b.cls != MaskClass::Manual);
                                for b in &mut self.boxes {
                                    b.enabled = true;
                                }
                                self.mark_editor_changed();
                            }
                        });
                    });
            });
    }

    // -----------------------------------------------------------------------
    // 5. Compact Batch Processing Window
    // -----------------------------------------------------------------------

    fn add_batch_paths(&mut self, paths: Vec<PathBuf>) {
        for p in paths {
            if p.is_dir() {
                if let Ok(entries) = std::fs::read_dir(&p) {
                    for e in entries.flatten() {
                        let ep = e.path();
                        if is_image_path(&ep) && !self.batch_items.iter().any(|x| x.path == ep) {
                            self.batch_items.push(BatchItem {
                                path: ep,
                                status: BatchItemStatus::Pending,
                            });
                        }
                    }
                }
            } else if is_image_path(&p) && !self.batch_items.iter().any(|x| x.path == p) {
                self.batch_items.push(BatchItem {
                    path: p,
                    status: BatchItemStatus::Pending,
                });
            }
        }
        if self.batch_out_dir.is_none() {
            if let Some(first) = self.batch_items.first() {
                if let Some(parent) = first.path.parent() {
                    self.batch_out_dir = Some(parent.join("masked_output"));
                }
            }
        }
    }

    fn start_batch(&mut self, ctx: &egui::Context) {
        let Some(engine) = self.engine.clone() else {
            return;
        };
        if self.batch_items.is_empty() || self.batch_running {
            return;
        }
        let out_dir = self.batch_out_dir.clone().unwrap_or_else(|| {
            self.batch_items[0]
                .path
                .parent()
                .unwrap_or_else(|| Path::new("."))
                .join("masked_output")
        });
        self.batch_out_dir = Some(out_dir.clone());
        for it in &mut self.batch_items {
            it.status = BatchItemStatus::Pending;
        }
        self.batch_done = 0;
        self.batch_running = true;

        let paths: Vec<PathBuf> = self.batch_items.iter().map(|i| i.path.clone()).collect();
        let style = self.cfg.style.clone();
        let conf_thr = self.cfg.conf_threshold;
        let det_cfg = DetectConfig {
            slice_tall: self.cfg.slice_tall,
            ..DetectConfig::default()
        };
        let history = self.history.clone();
        let batch_id = format!(
            "batch_{}",
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap_or_default()
                .as_millis()
        );
        let tx = self.tx.clone();
        let ctx_c = ctx.clone();

        std::thread::spawn(move || {
            let _ = std::fs::create_dir_all(&out_dir);
            let total = paths.len();
            let mut ok = 0usize;
            for (idx, p) in paths.into_iter().enumerate() {
                let _ = tx.send(AppEvent::BatchProgress {
                    index: idx,
                    status: BatchItemStatus::Running,
                });
                ctx_c.request_repaint();

                let res: Result<(usize, HistoryMeta, RgbaImage)> = (|| {
                    let img = image::open(&p)?;
                    let orig = img.to_rgba8();
                    let (boxes, ms) = engine.detect(&img, &det_cfg)?;
                    let n = boxes.iter().filter(|b| b.score >= conf_thr).count();
                    let masked = apply_masks(&orig, &boxes, conf_thr, &style);
                    let stem = p.file_stem().unwrap_or_default().to_string_lossy();
                    let file_name = p
                        .file_name()
                        .unwrap_or_default()
                        .to_string_lossy()
                        .to_string();
                    let dst = out_dir.join(format!("{stem}_masked.png"));
                    save_rgba_to_path(&masked, &dst)?;
                    let meta = history.save_new_with_batch(
                        &orig,
                        &masked,
                        boxes,
                        style.clone(),
                        conf_thr,
                        ms,
                        file_name,
                        Some(batch_id.clone()),
                        Some(dst),
                    )?;
                    Ok((n, meta, masked))
                })();

                match res {
                    Ok((n, meta, masked_rgba)) => {
                        ok += 1;
                        let _ = tx.send(AppEvent::BatchItemSaved { meta, masked_rgba });
                        let _ = tx.send(AppEvent::BatchProgress {
                            index: idx,
                            status: BatchItemStatus::Done(n),
                        });
                    }
                    Err(_) => {
                        let _ = tx.send(AppEvent::BatchProgress {
                            index: idx,
                            status: BatchItemStatus::Failed,
                        });
                    }
                }
                ctx_c.request_repaint();
            }
            let _ = tx.send(AppEvent::BatchDone {
                batch_id,
                total,
                ok,
                out_dir,
            });
            ctx_c.request_repaint();
        });
    }

    fn draw_batch_window(&mut self, ctx: &egui::Context) {
        if !self.show_batch || !matches!(self.surface, SurfaceMode::Gallery | SurfaceMode::Editor) {
            return;
        }
        let mut open = self.show_batch;
        let mut close_after_preview = false;
        egui::Window::new("批量打码")
            .open(&mut open)
            .collapsible(false)
            .default_size([400.0, 320.0])
            .frame(
                egui::Frame::NONE
                    .fill(SURFACE)
                    .corner_radius(CornerRadius::same(14))
                    .stroke(Stroke::new(1.0, BORDER))
                    .shadow(Shadow {
                        offset: [0, 8],
                        blur: 24,
                        spread: 0,
                        color: Color32::from_rgba_unmultiplied(15, 23, 42, 30),
                    })
                    .inner_margin(egui::Margin::same(14)),
            )
            .show(ctx, |ui| {
                ui.horizontal(|ui| {
                    if ui
                        .add_enabled(!self.batch_running, egui::Button::new("选图片"))
                        .clicked()
                    {
                        if let Some(files) = rfd::FileDialog::new()
                            .add_filter("图片", &["png", "jpg", "jpeg", "webp", "bmp"])
                            .pick_files()
                        {
                            self.add_batch_paths(files);
                        }
                    }
                    if ui
                        .add_enabled(!self.batch_running, egui::Button::new("选文件夹"))
                        .clicked()
                    {
                        if let Some(dir) = rfd::FileDialog::new().pick_folder() {
                            self.add_batch_paths(vec![dir]);
                        }
                    }
                    if !self.batch_items.is_empty()
                        && ui
                            .add_enabled(!self.batch_running, egui::Button::new("清空"))
                            .clicked()
                    {
                        self.batch_items.clear();
                        self.batch_done = 0;
                    }
                });

                ui.add_space(8.0);
                let list_h = (ui.available_height() - 62.0).max(110.0);
                egui::Frame::NONE
                    .fill(CANVAS_BG)
                    .corner_radius(CornerRadius::same(8))
                    .inner_margin(egui::Margin::same(8))
                    .show(ui, |ui| {
                        egui::ScrollArea::vertical().max_height(list_h).show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            if self.batch_items.is_empty() {
                                ui.add_space(34.0);
                                ui.vertical_centered(|ui| {
                                    ui.label(
                                        egui::RichText::new("可把多张图或文件夹直接拖进窗口")
                                            .size(12.5)
                                            .color(INK_MUTED),
                                    );
                                });
                            } else {
                                for it in &self.batch_items {
                                    ui.horizontal(|ui| {
                                        let name = it
                                            .path
                                            .file_name()
                                            .unwrap_or_default()
                                            .to_string_lossy()
                                            .to_string();
                                        ui.label(egui::RichText::new(name).size(12.5).color(INK));
                                        ui.with_layout(
                                            egui::Layout::right_to_left(egui::Align::Center),
                                            |ui| match it.status {
                                                BatchItemStatus::Pending => {
                                                    ui.label(
                                                        egui::RichText::new("等待")
                                                            .size(12.0)
                                                            .color(INK_MUTED),
                                                    );
                                                }
                                                BatchItemStatus::Running => {
                                                    ui.label(
                                                        egui::RichText::new("处理中…")
                                                            .size(12.0)
                                                            .color(ACCENT_BLUE),
                                                    );
                                                }
                                                BatchItemStatus::Done(n) => {
                                                    ui.label(
                                                        egui::RichText::new(format!("完成 ({n}处)"))
                                                            .size(12.0)
                                                            .color(ACCENT_GREEN),
                                                    );
                                                }
                                                BatchItemStatus::Failed => {
                                                    ui.label(
                                                        egui::RichText::new("失败")
                                                            .size(12.0)
                                                            .color(DANGER),
                                                    );
                                                }
                                            },
                                        );
                                    });
                                }
                            }
                        });
                    });

                ui.add_space(8.0);
                if self.batch_running || self.batch_done > 0 {
                    let frac = if self.batch_items.is_empty() {
                        0.0
                    } else {
                        self.batch_done as f32 / self.batch_items.len() as f32
                    };
                    ui.add(
                        egui::ProgressBar::new(frac)
                            .desired_height(6.0)
                            .fill(ACCENT_GREEN),
                    );
                    ui.add_space(6.0);
                }

                ui.horizontal(|ui| {
                    let can_start =
                        !self.batch_running && !self.batch_items.is_empty() && self.model_ready;
                    if ui
                        .add_enabled(
                            can_start,
                            egui::Button::new(
                                egui::RichText::new("开始打码").color(Color32::WHITE),
                            )
                            .fill(ACCENT)
                            .corner_radius(CornerRadius::same(8)),
                        )
                        .clicked()
                    {
                        self.start_batch(ctx);
                    }
                    if let Some(bf) = self.last_batch_filter.clone() {
                        if !self.batch_running && ghost_pill_button(ui, "预览本批").clicked() {
                            self.active_batch_filter = Some(bf);
                            close_after_preview = true;
                            if self.surface != SurfaceMode::Gallery {
                                self.show_normal_window(ctx, SurfaceMode::Gallery);
                            }
                        }
                    }
                    if let Some(dir) = &self.batch_out_dir {
                        if dir.exists() && ghost_pill_button(ui, "打开输出目录").clicked() {
                            open_folder_in_os(dir);
                        }
                    }
                });
            });
        self.show_batch = open && !close_after_preview;
    }

    fn handle_shortcuts_and_drops(&mut self, ctx: &egui::Context) {
        if !matches!(self.surface, SurfaceMode::Gallery | SurfaceMode::Editor) {
            return;
        }
        let dropped: Vec<PathBuf> = ctx.input(|i| {
            i.raw
                .dropped_files
                .iter()
                .map(|f| f.path().to_path_buf())
                .filter(|p| !p.as_os_str().is_empty())
                .collect()
        });
        if !dropped.is_empty() {
            if dropped.len() == 1 && dropped[0].is_file() && !self.show_batch {
                self.import_image_file(dropped[0].clone(), ctx, true);
            } else {
                self.show_batch = true;
                self.add_batch_paths(dropped);
            }
        }

        if ctx.egui_wants_keyboard_input() || self.recording_hotkey {
            return;
        }

        let mut do_open = false;
        let mut do_paste = false;
        let mut do_copy = false;
        let mut do_save = false;
        let mut do_undo = false;
        let mut do_fit = false;
        let mut nav_delta: i32 = 0;

        ctx.input_mut(|i| {
            if i.consume_key(Modifiers::COMMAND, Key::O) {
                do_open = true;
            }
            if i.consume_key(Modifiers::COMMAND, Key::V) {
                do_paste = true;
            }
            if i.consume_key(Modifiers::COMMAND, Key::C) {
                do_copy = true;
            }
            if i.consume_key(Modifiers::COMMAND, Key::S) {
                do_save = true;
            }
            if i.consume_key(Modifiers::COMMAND, Key::Z) {
                do_undo = true;
            }
            if i.consume_key(Modifiers::NONE, Key::R) {
                do_fit = true;
            }
            if i.consume_key(Modifiers::NONE, Key::ArrowLeft) {
                nav_delta = -1;
            }
            if i.consume_key(Modifiers::NONE, Key::ArrowRight) {
                nav_delta = 1;
            }
            if i.consume_key(Modifiers::NONE, Key::Escape) {
                self.show_editor_settings = false;
                self.show_app_settings = false;
            }
            self.peek_original = i.key_down(Key::Space);
        });

        if do_open {
            if let Some(p) = pick_single_image() {
                self.import_image_file(p, ctx, true);
            }
        }
        if do_paste {
            self.paste_clipboard(ctx);
        }
        if self.surface == SurfaceMode::Editor {
            if do_copy {
                self.copy_editor_clipboard(ctx);
            }
            if do_save {
                self.save_editor_file(ctx);
            }
            if do_undo {
                self.undo();
            }
            if do_fit {
                self.fit_next = true;
            }
            if nav_delta != 0 {
                let list: Vec<HistoryMeta> = match &self.active_batch_filter {
                    Some(bf) => self
                        .history_items
                        .iter()
                        .filter(|m| m.batch_id.as_deref() == Some(bf.batch_id.as_str()))
                        .cloned()
                        .collect(),
                    None => self.history_items.clone(),
                };
                if let Some(cur_id) = &self.editing_id {
                    if let Some(pos) = list.iter().position(|m| &m.id == cur_id) {
                        let next_pos = (pos as i32 + nav_delta).clamp(0, (list.len() as i32) - 1) as usize;
                        if next_pos != pos {
                            self.sync_editor_preview_and_persist(ctx);
                            let target = list[next_pos].clone();
                            self.open_history_in_editor(&target, ctx);
                        }
                    }
                }
            }
        }
    }
}

impl eframe::App for MaskerApp {
    fn logic(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        if !self.macos_hook_installed {
            let tx_os = self.tx.clone();
            let ctx_os = ctx.clone();
            self.macos_hook_installed = platform::install_macos_reopen_hook(move || {
                let _ = tx_os.send(AppEvent::ReopenFromOs);
                ctx_os.request_repaint();
            });
        }
        self.poll_events(ctx);

        if self.pending_demo_banner {
            self.pending_demo_banner = false;
            if let Some(first) = self.history_items.first().cloned() {
                if let Ok(masked) = self.history.load_masked(&first.id) {
                    self.enter_banner(ctx, first, masked, true);
                }
            }
        }

        // Close button hides to system tray instead of exiting the background service
        if !self.quitting
            && self.cfg.close_to_tray
            && ctx.input(|i| i.viewport().close_requested())
        {
            ctx.send_viewport_cmd(ViewportCommand::CancelClose);
            self.hide_to_tray(ctx);
        }
    }

    fn ui(&mut self, ui: &mut egui::Ui, _frame: &mut eframe::Frame) {
        let ctx = ui.ctx().clone();
        self.handle_shortcuts_and_drops(&ctx);

        match self.surface {
            SurfaceMode::Hidden => {}
            SurfaceMode::Snipping => {
                egui::CentralPanel::default()
                    .frame(egui::Frame::NONE.fill(Color32::BLACK))
                    .show(ui, |ui| self.draw_snipping_overlay(ui));
            }
            SurfaceMode::Banner => {
                egui::CentralPanel::default()
                    .frame(egui::Frame::NONE.fill(BAR_BG))
                    .show(ui, |ui| self.draw_banner(ui));
            }
            SurfaceMode::Gallery => {
                self.draw_gallery(ui);
                self.draw_batch_window(&ctx);
            }
            SurfaceMode::Editor => {
                egui::CentralPanel::default()
                    .frame(egui::Frame::NONE.fill(CANVAS_BG))
                    .show(ui, |ui| self.draw_editor(ui));
                self.draw_batch_window(&ctx);
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Helpers & Minimal UI Widgets
// ---------------------------------------------------------------------------

fn wechat_bar_frame() -> egui::Frame {
    egui::Frame::NONE
        .fill(BAR_BG)
        .corner_radius(CornerRadius::same(10))
        .stroke(Stroke::new(1.0, BAR_BORDER))
        .shadow(Shadow {
            offset: [0, 6],
            blur: 18,
            spread: 0,
            color: Color32::from_rgba_unmultiplied(0, 0, 0, 72),
        })
        .inner_margin(egui::Margin::symmetric(8, 5))
}

fn bar_divider(ui: &mut egui::Ui) {
    let (rect, _) = ui.allocate_exact_size(Vec2::new(9.0, 22.0), Sense::hover());
    ui.painter().line_segment(
        [
            Pos2::new(rect.center().x, rect.top() + 3.0),
            Pos2::new(rect.center().x, rect.bottom() - 3.0),
        ],
        Stroke::new(1.0, BAR_DIVIDER),
    );
}

fn ghost_pill_button(ui: &mut egui::Ui, label: &str) -> egui::Response {
    ui.add(
        egui::Button::new(egui::RichText::new(label).size(12.5).color(INK))
            .fill(Color32::TRANSPARENT)
            .stroke(Stroke::NONE)
            .corner_radius(CornerRadius::same(8))
            .min_size(Vec2::new(42.0, 26.0)),
    )
}

fn segment_pill(ui: &mut egui::Ui, label: &str, active: bool) -> egui::Response {
    ui.add(
        egui::Button::new(
            egui::RichText::new(label)
                .size(12.5)
                .color(if active { INK } else { INK_MUTED }),
        )
        .fill(if active {
            SURFACE_SUBTLE
        } else {
            Color32::TRANSPARENT
        })
        .stroke(Stroke::NONE)
        .corner_radius(CornerRadius::same(8))
        .min_size(Vec2::new(44.0, 26.0)),
    )
}

fn make_thumbnail(img: &RgbaImage, max_side: u32) -> RgbaImage {
    let (w, h) = img.dimensions();
    if w.max(h) <= max_side {
        return img.clone();
    }
    let s = max_side as f32 / w.max(h) as f32;
    let nw = ((w as f32) * s).round().max(1.0) as u32;
    let nh = ((h as f32) * s).round().max(1.0) as u32;
    imageops::resize(img, nw, nh, imageops::FilterType::Triangle)
}

fn copy_rgba_to_clipboard(rgba: &RgbaImage) -> Result<()> {
    let (w, h) = rgba.dimensions();
    let data = arboard::ImageData {
        width: w as usize,
        height: h as usize,
        bytes: Cow::Borrowed(rgba.as_raw()),
    };
    arboard::Clipboard::new()?.set_image(data)?;
    Ok(())
}

fn pick_single_image() -> Option<PathBuf> {
    rfd::FileDialog::new()
        .add_filter("图片", &["png", "jpg", "jpeg", "webp", "bmp"])
        .pick_file()
}

fn is_image_path(p: &Path) -> bool {
    matches!(
        p.extension()
            .and_then(|e| e.to_str())
            .map(|s| s.to_ascii_lowercase())
            .as_deref(),
        Some("png" | "jpg" | "jpeg" | "webp" | "bmp")
    )
}

fn save_rgba_to_path(rgba: &RgbaImage, path: &Path) -> Result<()> {
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .map(|s| s.to_ascii_lowercase());
    if matches!(ext.as_deref(), Some("jpg" | "jpeg")) {
        DynamicImage::ImageRgba8(rgba.clone()).to_rgb8().save(path)?;
    } else {
        rgba.save(path)?;
    }
    Ok(())
}

fn open_folder_in_os(dir: &Path) {
    #[cfg(target_os = "windows")]
    let _ = std::process::Command::new("explorer").arg(dir).spawn();
    #[cfg(target_os = "macos")]
    let _ = std::process::Command::new("open").arg(dir).spawn();
    #[cfg(target_os = "linux")]
    let _ = std::process::Command::new("xdg-open").arg(dir).spawn();
}

fn install_cjk_fonts(ctx: &egui::Context) {
    let font_candidates = [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyh.ttf",
        r"C:\Windows\Fonts\simhei.ttf",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/Supplemental/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    ];
    for p in font_candidates {
        if let Ok(bytes) = std::fs::read(p) {
            let mut defs = FontDefinitions::default();
            defs.font_data
                .insert("cjk".into(), Arc::new(FontData::from_owned(bytes)));
            defs.families
                .entry(FontFamily::Proportional)
                .or_default()
                .insert(0, "cjk".into());
            ctx.set_fonts(defs);
            return;
        }
    }
}

fn apply_clean_light_theme(ctx: &egui::Context) {
    let mut visuals = egui::Visuals::light();
    visuals.panel_fill = CANVAS_BG;
    visuals.window_fill = SURFACE;
    visuals.extreme_bg_color = CANVAS_BG;
    visuals.override_text_color = Some(INK);
    visuals.widgets.inactive.bg_fill = SURFACE_SUBTLE;
    visuals.widgets.inactive.weak_bg_fill = Color32::TRANSPARENT;
    visuals.widgets.inactive.bg_stroke = Stroke::NONE;
    visuals.widgets.hovered.bg_fill = Color32::from_rgb(228, 231, 237);
    visuals.widgets.hovered.weak_bg_fill = Color32::from_rgb(232, 235, 240);
    visuals.widgets.hovered.bg_stroke = Stroke::NONE;
    visuals.widgets.active.bg_fill = Color32::from_rgb(218, 222, 230);
    visuals.widgets.active.bg_stroke = Stroke::NONE;
    visuals.selection.bg_fill = ACCENT;
    visuals.window_corner_radius = CornerRadius::same(14);
    ctx.set_visuals(visuals);
}

fn main() -> eframe::Result<()> {
    let cli_arg = std::env::args().nth(1);
    // If an instance is already running (e.g. hidden in tray), wake it instead of spawning a duplicate
    if cli_arg.as_deref() != Some("--tray")
        && cli_arg.as_deref() != Some("--demo-banner")
        && platform::try_wake_existing_instance(cli_arg.as_deref())
    {
        return Ok(());
    }
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_title("打码助手")
            .with_inner_size(MAIN_WIN_SIZE)
            .with_min_inner_size([250.0, 64.0])
            .with_drag_and_drop(true),
        ..Default::default()
    };
    eframe::run_native(
        "Avatar Masker",
        options,
        Box::new(move |cc| Ok(Box::new(MaskerApp::new(cc, cli_arg)))),
    )
}
