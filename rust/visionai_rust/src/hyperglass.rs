//! Puentes PyO3 al motor nativo HyperGlass (`rf-glass`, licencia MIT de rustyfiles):
//! captura la pantalla real detrás de la ventana en Windows (Windows.Graphics.Capture con
//! exclusión por sesión en Win11 24H2+/26H2 o DXGI Desktop Duplication) y renderiza
//! refracción óptica real de bordes, escarcha Gaussiana y lentes claras (`ApplyLens`)
//! en Direct3D 11 + DirectComposition (`topmost = false`) detrás de WebView2.

#[cfg(windows)]
mod imp {
    use core::ffi::c_void;
    use rf_glass::{CaptureMode, GlassState, LensSpec, LookParams};
    use windows::Win32::Foundation::{HWND, LPARAM, LRESULT, WPARAM};
    use windows::Win32::UI::HiDpi::{GetDpiForWindow, GetSystemMetricsForDpi};
    use windows::Win32::UI::Shell::{DefSubclassProc, RemoveWindowSubclass, SetWindowSubclass};
    use windows::Win32::UI::WindowsAndMessaging::{
        IsZoomed, NCCALCSIZE_PARAMS, SM_CXPADDEDBORDER, SM_CXSIZEFRAME, SM_CYSIZEFRAME,
        SWP_FRAMECHANGED, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOOWNERZORDER, SWP_NOSIZE, SWP_NOZORDER,
        SetWindowPos, WM_NCCALCSIZE,
    };

    const GLASS_SUBCLASS_ID: usize = 0x5A70_6C61;

    /// Subclase nativa sin GIL: extiende el área cliente hasta `y = 0` (`WM_NCCALCSIZE = 0`)
    /// conservando `WS_CAPTION | WS_THICKFRAME` para mantener esquinas redondeadas de Win11,
    /// sombra DWM y Snap nativo mientras `rf-glass` dibuja cristal real bajo la barra de título.
    unsafe extern "system" fn glass_nccalc_proc(
        hwnd: HWND,
        msg: u32,
        wparam: WPARAM,
        lparam: LPARAM,
        _uid: usize,
        _ref_data: usize,
    ) -> LRESULT {
        if msg == WM_NCCALCSIZE && wparam.0 != 0 && lparam.0 != 0 {
            if IsZoomed(hwnd).as_bool() {
                let params = &mut *(lparam.0 as *mut NCCALCSIZE_PARAMS);
                let dpi = GetDpiForWindow(hwnd);
                let dpi = if dpi == 0 { 96 } else { dpi };
                let fx = GetSystemMetricsForDpi(SM_CXSIZEFRAME, dpi)
                    + GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi);
                let fy = GetSystemMetricsForDpi(SM_CYSIZEFRAME, dpi)
                    + GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi);
                params.rgrc[0].left += fx;
                params.rgrc[0].top += fy;
                params.rgrc[0].right -= fx;
                params.rgrc[0].bottom -= fy;
            }
            return LRESULT(0);
        }
        DefSubclassProc(hwnd, msg, wparam, lparam)
    }

    pub fn set_borderless(hwnd: isize, enabled: bool) -> bool {
        if hwnd == 0 {
            return false;
        }
        let hw = HWND(hwnd as *mut c_void);
        unsafe {
            let ok = if enabled {
                SetWindowSubclass(hw, Some(glass_nccalc_proc), GLASS_SUBCLASS_ID, 0).as_bool()
            } else {
                RemoveWindowSubclass(hw, Some(glass_nccalc_proc), GLASS_SUBCLASS_ID).as_bool()
            };
            let _ = SetWindowPos(
                hw,
                None,
                0,
                0,
                0,
                0,
                SWP_FRAMECHANGED
                    | SWP_NOMOVE
                    | SWP_NOSIZE
                    | SWP_NOZORDER
                    | SWP_NOOWNERZORDER
                    | SWP_NOACTIVATE,
            );
            ok
        }
    }

    pub fn available() -> bool {
        true
    }

    pub fn attach(hwnd: isize, dark: bool) -> bool {
        rf_glass::attach(hwnd, dark)
    }

    pub fn detach(hwnd: isize) {
        rf_glass::detach(hwnd);
    }

    pub fn set_dark(hwnd: isize, dark: bool) {
        rf_glass::set_dark(hwnd, dark);
    }

    pub fn set_look(frost: f32, tint: f32, refraction: f32, saturation: f32) {
        rf_glass::set_look(LookParams {
            frost,
            tint,
            refraction,
            saturation,
        });
    }

    #[allow(clippy::too_many_arguments)]
    pub fn set_lens(
        hwnd: isize,
        slot: u8,
        key: u64,
        x: f32,
        y: f32,
        w: f32,
        h: f32,
        clip_x: f32,
        clip_y: f32,
        clip_w: f32,
        clip_h: f32,
        radius: f32,
        animate: bool,
    ) {
        let spec = LensSpec {
            key,
            rect: [x, y, w, h],
            clip: [clip_x, clip_y, clip_w, clip_h],
            radius,
        };
        rf_glass::set_lens(hwnd, slot, Some(spec), animate);
    }

    pub fn clear_lens(hwnd: isize, slot: u8, fade: bool) {
        rf_glass::set_lens(hwnd, slot, None, fade);
    }

    pub fn state(hwnd: isize) -> String {
        match rf_glass::state(hwnd) {
            GlassState::Off => "off".into(),
            GlassState::Starting => "starting".into(),
            GlassState::Running => "running".into(),
            GlassState::Failed(why) => format!("failed:{why}"),
        }
    }

    pub fn capture_mode() -> String {
        match rf_glass::capture_mode() {
            CaptureMode::Off => "off".into(),
            CaptureMode::Session => "session".into(),
            CaptureMode::Affinity => "affinity".into(),
        }
    }

    pub fn backdrop_luma(hwnd: isize) -> Option<f32> {
        rf_glass::backdrop_luma(hwnd)
    }

    pub fn shown(hwnd: isize) {
        rf_glass::shown(hwnd);
    }
}

#[cfg(not(windows))]
mod imp {
    pub fn available() -> bool {
        false
    }
    pub fn attach(_hwnd: isize, _dark: bool) -> bool {
        false
    }
    pub fn detach(_hwnd: isize) {}
    pub fn set_dark(_hwnd: isize, _dark: bool) {}
    pub fn set_look(_frost: f32, _tint: f32, _refraction: f32, _saturation: f32) {}
    #[allow(clippy::too_many_arguments)]
    pub fn set_lens(
        _hwnd: isize,
        _slot: u8,
        _key: u64,
        _x: f32,
        _y: f32,
        _w: f32,
        _h: f32,
        _clip_x: f32,
        _clip_y: f32,
        _clip_w: f32,
        _clip_h: f32,
        _radius: f32,
        _animate: bool,
    ) {
    }
    pub fn clear_lens(_hwnd: isize, _slot: u8, _fade: bool) {}
    pub fn state(_hwnd: isize) -> String {
        "off".into()
    }
    pub fn capture_mode() -> String {
        "off".into()
    }
    pub fn backdrop_luma(_hwnd: isize) -> Option<f32> {
        None
    }
    pub fn shown(_hwnd: isize) {}
    pub fn set_borderless(_hwnd: isize, _enabled: bool) -> bool {
        false
    }
}

pub use imp::*;
