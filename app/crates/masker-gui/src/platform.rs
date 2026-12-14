//! Platform integration helpers:
//! 1. Cross-platform single-instance loopback wakeup (double-clicking the app while hidden
//!    in the tray wakes the running instance instead of spawning a duplicate).
//! 2. macOS AppKit `applicationShouldHandleReopen:hasVisibleWindows:` hook + app activation,
//!    so clicking the Dock icon or double-clicking `AvatarMasker.app` in Finder after closing
//!    the window reliably brings the Gallery window back to the front.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::PathBuf;
use std::time::Duration;

use crate::config::app_data_dir;

fn instance_port_file() -> PathBuf {
    app_data_dir().join("instance.port")
}

/// Try to wake an already-running instance. Returns `true` if an existing instance
/// acknowledged the wakeup (caller should exit immediately).
pub fn try_wake_existing_instance(open_path: Option<&str>) -> bool {
    let Ok(txt) = std::fs::read_to_string(instance_port_file()) else {
        return false;
    };
    let Ok(port) = txt.trim().parse::<u16>() else {
        return false;
    };
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(250)) else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_millis(300)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(300)));
    let msg = match open_path {
        Some(p) if !p.is_empty() => format!("OPEN:{p}\n"),
        _ => "SHOW\n".to_string(),
    };
    if stream.write_all(msg.as_bytes()).is_err() {
        return false;
    }
    let mut ack = [0u8; 8];
    matches!(stream.read(&mut ack), Ok(n) if n >= 2 && &ack[..2] == b"OK")
}

/// Start a lightweight localhost listener so subsequent launches wake this instance.
pub fn start_single_instance_listener<F>(on_cmd: F)
where
    F: Fn(Option<PathBuf>) + Send + 'static,
{
    let Ok(listener) = TcpListener::bind(("127.0.0.1", 0)) else {
        return;
    };
    let Ok(addr) = listener.local_addr() else {
        return;
    };
    let _ = std::fs::write(instance_port_file(), addr.port().to_string());

    std::thread::spawn(move || {
        for stream in listener.incoming().flatten() {
            let mut s = stream;
            let _ = s.set_read_timeout(Some(Duration::from_millis(300)));
            let mut buf = String::new();
            let _ = s.read_to_string(&mut buf);
            let _ = s.write_all(b"OK");
            let line = buf.lines().next().unwrap_or("").trim();
            if let Some(rest) = line.strip_prefix("OPEN:") {
                if !rest.is_empty() {
                    on_cmd(Some(PathBuf::from(rest)));
                    continue;
                }
            }
            if line == "SHOW" || line.is_empty() {
                on_cmd(None);
            }
        }
    });
}

#[cfg(target_os = "macos")]
mod macos {
    use std::ffi::{c_char, c_void, CStr};
    use std::sync::atomic::{AtomicBool, AtomicPtr, Ordering};
    use std::sync::OnceLock;

    #[link(name = "objc")]
    extern "C" {
        fn objc_getClass(name: *const c_char) -> *mut c_void;
        fn sel_registerName(name: *const c_char) -> *mut c_void;
        fn object_getClass(obj: *mut c_void) -> *mut c_void;
        fn class_getInstanceMethod(cls: *mut c_void, sel: *mut c_void) -> *mut c_void;
        fn method_setImplementation(method: *mut c_void, imp: *mut c_void) -> *mut c_void;
        fn class_addMethod(
            cls: *mut c_void,
            sel: *mut c_void,
            imp: *mut c_void,
            types: *const c_char,
        ) -> bool;
        fn objc_msgSend();
    }

    type ReopenFn = extern "C" fn(*mut c_void, *mut c_void, *mut c_void, bool) -> bool;

    static HOOK_INSTALLED: AtomicBool = AtomicBool::new(false);
    static ORIG_REOPEN_IMP: AtomicPtr<c_void> = AtomicPtr::new(std::ptr::null_mut());
    static ON_REOPEN: OnceLock<Box<dyn Fn() + Send + Sync>> = OnceLock::new();

    unsafe fn sel(name: &[u8]) -> *mut c_void {
        sel_registerName(CStr::from_bytes_with_nul_unchecked(name).as_ptr())
    }

    unsafe fn msg_send_0(obj: *mut c_void, s: *mut c_void) -> *mut c_void {
        let f: extern "C" fn(*mut c_void, *mut c_void) -> *mut c_void =
            std::mem::transmute(objc_msgSend as *const ());
        f(obj, s)
    }

    unsafe fn msg_send_bool(obj: *mut c_void, s: *mut c_void, arg: bool) {
        let f: extern "C" fn(*mut c_void, *mut c_void, bool) =
            std::mem::transmute(objc_msgSend as *const ());
        f(obj, s, arg);
    }

    extern "C" fn hooked_should_handle_reopen(
        this: *mut c_void,
        selector: *mut c_void,
        app: *mut c_void,
        has_visible_windows: bool,
    ) -> bool {
        if let Some(cb) = ON_REOPEN.get() {
            cb();
        }
        let orig = ORIG_REOPEN_IMP.load(Ordering::Acquire);
        if !orig.is_null() {
            let f: ReopenFn = unsafe { std::mem::transmute(orig) };
            f(this, selector, app, has_visible_windows)
        } else {
            true
        }
    }

    /// Install an AppKit `applicationShouldHandleReopen:hasVisibleWindows:` hook on
    /// `[NSApp delegate]` so clicking the Dock icon or double-clicking the `.app`
    /// while hidden in the menu bar immediately brings the window back.
    pub fn install_reopen_hook<F>(cb: F) -> bool
    where
        F: Fn() + Send + Sync + 'static,
    {
        if HOOK_INSTALLED.load(Ordering::Acquire) {
            return true;
        }
        let _ = ON_REOPEN.set(Box::new(cb));
        unsafe {
            let ns_app_cls = objc_getClass(b"NSApplication\0".as_ptr() as *const c_char);
            if ns_app_cls.is_null() {
                return false;
            }
            let app = msg_send_0(ns_app_cls, sel(b"sharedApplication\0"));
            if app.is_null() {
                return false;
            }
            let delegate = msg_send_0(app, sel(b"delegate\0"));
            if delegate.is_null() {
                return false;
            }
            let del_cls = object_getClass(delegate);
            if del_cls.is_null() {
                return false;
            }
            let reopen_sel = sel(b"applicationShouldHandleReopen:hasVisibleWindows:\0");
            let new_imp = hooked_should_handle_reopen as *mut c_void;
            let method = class_getInstanceMethod(del_cls, reopen_sel);
            if !method.is_null() {
                let prev = method_setImplementation(method, new_imp);
                ORIG_REOPEN_IMP.store(prev, Ordering::Release);
            } else {
                // Signature: BOOL (c) self (@) _cmd (:) NSApplication* (@) BOOL (c)
                let _ = class_addMethod(
                    del_cls,
                    reopen_sel,
                    new_imp,
                    b"c@:@c\0".as_ptr() as *const c_char,
                );
            }
            HOOK_INSTALLED.store(true, Ordering::Release);
            true
        }
    }

    /// Bring this macOS app to the foreground above Finder/other apps.
    pub fn activate_app() {
        unsafe {
            let ns_app_cls = objc_getClass(b"NSApplication\0".as_ptr() as *const c_char);
            if ns_app_cls.is_null() {
                return;
            }
            let app = msg_send_0(ns_app_cls, sel(b"sharedApplication\0"));
            if !app.is_null() {
                msg_send_bool(app, sel(b"activateIgnoringOtherApps:\0"), true);
            }
        }
    }
}

#[cfg(target_os = "macos")]
pub fn install_macos_reopen_hook<F>(cb: F) -> bool
where
    F: Fn() + Send + Sync + 'static,
{
    macos::install_reopen_hook(cb)
}

#[cfg(not(target_os = "macos"))]
pub fn install_macos_reopen_hook<F>(_cb: F) -> bool
where
    F: Fn() + Send + Sync + 'static,
{
    true
}

#[cfg(target_os = "macos")]
pub fn activate_app_foreground() {
    macos::activate_app();
}

#[cfg(not(target_os = "macos"))]
pub fn activate_app_foreground() {}
