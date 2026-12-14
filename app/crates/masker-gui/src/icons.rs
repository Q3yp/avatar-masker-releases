//! Crisp, DPI-independent minimal vector icons rendered directly via `egui::Painter`.
//! Styled after WeChat's screenshot toolbar: clean 1.5px geometric strokes, zero font-glyph issues.

use eframe::egui::{self, Color32, CornerRadius, Pos2, Rect, Response, Sense, Stroke, StrokeKind, Vec2};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Icon {
    Back,
    Scissors,
    Clipboard,
    Plus,
    Layers,
    Gear,
    Mosaic,
    ColorBlock,
    Frosted,
    Blur,
    Solid,
    Avatar,
    Username,
    Eye,
    Sliders,
    Undo,
    Reset,
    Save,
    Copy,
    Check,
    Close,
    Edit,
    Gallery,
    Trash,
}

/// Square icon button with subtle hover/active background and optional hover tooltip.
pub fn icon_button(
    ui: &mut egui::Ui,
    icon: Icon,
    size: f32,
    icon_color: Color32,
    hover_bg: Color32,
    active_bg: Option<Color32>,
    tooltip: &str,
) -> Response {
    let (rect, resp) = ui.allocate_exact_size(Vec2::splat(size), Sense::click());
    if ui.is_rect_visible(rect) {
        let bg = if let Some(abg) = active_bg {
            abg
        } else if resp.hovered() {
            hover_bg
        } else {
            Color32::TRANSPARENT
        };
        if bg != Color32::TRANSPARENT {
            ui.painter().rect_filled(rect, CornerRadius::same(7), bg);
        }
        let col = if resp.hovered() && active_bg.is_none() {
            brighten_or_keep(icon_color)
        } else {
            icon_color
        };
        paint_icon(ui.painter(), rect.center(), (size * 0.50).clamp(13.0, 19.0), icon, col);
    }
    if tooltip.is_empty() {
        resp
    } else {
        resp.on_hover_text(tooltip)
    }
}

fn brighten_or_keep(c: Color32) -> Color32 {
    // Slightly boost light-gray toolbar icons on hover; leave colored accents untouched
    if c.r() == c.g() && c.g() == c.b() && c.r() > 140 && c.r() < 245 {
        Color32::WHITE
    } else {
        c
    }
}

pub fn paint_icon(painter: &egui::Painter, c: Pos2, sz: f32, icon: Icon, col: Color32) {
    let u = sz / 20.0; // 20x20 virtual icon grid centered at c
    let p = |x: f32, y: f32| Pos2::new(c.x + (x - 10.0) * u, c.y + (y - 10.0) * u);
    let r = |x1: f32, y1: f32, x2: f32, y2: f32| Rect::from_min_max(p(x1, y1), p(x2, y2));
    let st = Stroke::new((1.55 * u).clamp(1.3, 2.0), col);
    let st_thin = Stroke::new((1.25 * u).clamp(1.0, 1.6), col);

    match icon {
        Icon::Back => {
            painter.line_segment([p(15.5, 10.0), p(4.5, 10.0)], st);
            painter.line_segment([p(9.5, 5.0), p(4.5, 10.0)], st);
            painter.line_segment([p(9.5, 15.0), p(4.5, 10.0)], st);
        }
        Icon::Scissors => {
            painter.circle_stroke(p(6.0, 6.2), 2.5 * u, st);
            painter.circle_stroke(p(6.0, 13.8), 2.5 * u, st);
            painter.line_segment([p(8.1, 7.6), p(16.5, 14.2)], st);
            painter.line_segment([p(8.1, 12.4), p(16.5, 5.8)], st);
        }
        Icon::Clipboard => {
            painter.rect_stroke(r(4.5, 4.5, 15.5, 17.0), 2.2 * u, st, StrokeKind::Middle);
            painter.rect_filled(r(7.2, 2.6, 12.8, 5.4), 1.2 * u, col);
        }
        Icon::Plus => {
            painter.line_segment([p(10.0, 4.2), p(10.0, 15.8)], st);
            painter.line_segment([p(4.2, 10.0), p(15.8, 10.0)], st);
        }
        Icon::Layers => {
            let pts = [p(10.0, 3.2), p(17.0, 7.2), p(10.0, 11.2), p(3.0, 7.2), p(10.0, 3.2)];
            for w in pts.windows(2) {
                painter.line_segment([w[0], w[1]], st);
            }
            painter.line_segment([p(3.0, 11.2), p(10.0, 15.0)], st);
            painter.line_segment([p(10.0, 15.0), p(17.0, 11.2)], st);
            painter.line_segment([p(3.0, 14.5), p(10.0, 18.0)], st);
            painter.line_segment([p(10.0, 18.0), p(17.0, 14.5)], st);
        }
        Icon::Gear => {
            painter.circle_stroke(p(10.0, 10.0), 3.0 * u, st);
            painter.circle_stroke(p(10.0, 10.0), 6.2 * u, st_thin);
            for i in 0..8 {
                let ang = (i as f32) * std::f32::consts::FRAC_PI_4;
                let (sa, ca) = ang.sin_cos();
                painter.line_segment(
                    [p(10.0 + ca * 6.0, 10.0 + sa * 6.0), p(10.0 + ca * 8.2, 10.0 + sa * 8.2)],
                    st,
                );
            }
        }
        Icon::Mosaic => {
            // WeChat-style mosaic checkerboard inside rounded square
            painter.rect_stroke(r(3.2, 3.2, 16.8, 16.8), 2.2 * u, st, StrokeKind::Middle);
            let cell = 3.6;
            for row in 0..3 {
                for col_i in 0..3 {
                    if (row + col_i) % 2 == 0 {
                        let x1 = 4.6 + col_i as f32 * cell;
                        let y1 = 4.6 + row as f32 * cell;
                        painter.rect_filled(r(x1, y1, x1 + cell - 0.3, y1 + cell - 0.3), 0.4 * u, col);
                    }
                }
            }
        }
        Icon::ColorBlock => {
            // Crisp 2x2 large color-block quadrants (adaptive original-color mosaic)
            painter.rect_filled(r(3.4, 3.4, 9.4, 9.4), 1.4 * u, col);
            painter.rect_stroke(r(10.6, 3.4, 16.6, 9.4), 1.4 * u, st_thin, StrokeKind::Middle);
            painter.rect_stroke(r(3.4, 10.6, 9.4, 16.6), 1.4 * u, st_thin, StrokeKind::Middle);
            painter.rect_filled(r(10.6, 10.6, 16.6, 16.6), 1.4 * u, col);
        }
        Icon::Frosted => {
            // Frosted glass: soft outer ring + fine scattered crystal dots
            painter.circle_stroke(p(10.0, 10.0), 6.8 * u, st_thin);
            for (dx, dy, rad) in [
                (7.6, 7.6, 1.3),
                (12.2, 7.2, 1.0),
                (10.0, 10.2, 1.4),
                (7.2, 12.6, 1.0),
                (12.6, 12.2, 1.25),
            ] {
                painter.circle_filled(p(dx, dy), rad * u, col);
            }
        }
        Icon::Blur => {
            // Minimal concentric blur / waterdrop rings
            painter.circle_stroke(p(10.0, 10.0), 6.8 * u, st_thin);
            painter.circle_stroke(p(10.0, 10.0), 4.0 * u, st);
            painter.circle_filled(p(10.0, 10.0), 1.6 * u, col);
        }
        Icon::Solid => {
            // Solid block redaction
            painter.rect_filled(r(3.6, 3.6, 16.4, 16.4), 2.6 * u, col);
        }
        Icon::Avatar => {
            // Minimal person head + shoulders inside circle
            painter.circle_stroke(p(10.0, 7.2), 2.8 * u, st);
            let arc = [
                p(4.4, 16.6),
                p(5.8, 13.6),
                p(8.0, 12.6),
                p(12.0, 12.6),
                p(14.2, 13.6),
                p(15.6, 16.6),
            ];
            for w in arc.windows(2) {
                painter.line_segment([w[0], w[1]], st);
            }
        }
        Icon::Username => {
            // Clean "T" text / nameplate icon
            painter.line_segment([p(4.2, 5.2), p(15.8, 5.2)], st);
            painter.line_segment([p(10.0, 5.2), p(10.0, 15.8)], st);
            painter.line_segment([p(7.5, 15.8), p(12.5, 15.8)], st);
        }
        Icon::Eye => {
            let top = [p(2.5, 10.0), p(6.0, 6.2), p(10.0, 5.4), p(14.0, 6.2), p(17.5, 10.0)];
            let bot = [p(2.5, 10.0), p(6.0, 13.8), p(10.0, 14.6), p(14.0, 13.8), p(17.5, 10.0)];
            for w in top.windows(2) {
                painter.line_segment([w[0], w[1]], st);
            }
            for w in bot.windows(2) {
                painter.line_segment([w[0], w[1]], st);
            }
            painter.circle_filled(p(10.0, 10.0), 2.2 * u, col);
        }
        Icon::Sliders => {
            for (y, kx) in [(5.5, 7.2), (10.0, 13.0), (14.5, 8.8)] {
                painter.line_segment([p(3.5, y), p(16.5, y)], st_thin);
                painter.circle_filled(p(kx, y), 2.0 * u, col);
            }
        }
        Icon::Undo => {
            painter.line_segment([p(4.8, 8.2), p(8.4, 4.8)], st);
            painter.line_segment([p(4.8, 8.2), p(8.4, 11.4)], st);
            let curve = [
                p(5.2, 8.2),
                p(12.5, 8.2),
                p(15.4, 9.6),
                p(16.0, 12.2),
                p(14.8, 14.6),
                p(12.0, 15.4),
                p(7.5, 15.4),
            ];
            for w in curve.windows(2) {
                painter.line_segment([w[0], w[1]], st);
            }
        }
        Icon::Reset => {
            let ring = [
                p(15.2, 7.2),
                p(12.8, 4.4),
                p(8.6, 4.2),
                p(5.2, 6.6),
                p(4.6, 10.8),
                p(6.8, 14.6),
                p(11.0, 15.6),
                p(14.8, 13.6),
            ];
            for w in ring.windows(2) {
                painter.line_segment([w[0], w[1]], st);
            }
            painter.line_segment([p(15.6, 4.0), p(15.4, 7.6)], st);
            painter.line_segment([p(12.2, 7.6), p(15.4, 7.6)], st);
        }
        Icon::Save => {
            // WeChat download-into-tray icon
            painter.line_segment([p(10.0, 3.6), p(10.0, 12.6)], st);
            painter.line_segment([p(6.5, 9.4), p(10.0, 12.8)], st);
            painter.line_segment([p(13.5, 9.4), p(10.0, 12.8)], st);
            painter.line_segment([p(4.0, 12.6), p(4.0, 16.0)], st);
            painter.line_segment([p(4.0, 16.0), p(16.0, 16.0)], st);
            painter.line_segment([p(16.0, 16.0), p(16.0, 12.6)], st);
        }
        Icon::Copy => {
            painter.rect_stroke(r(7.2, 7.0, 16.2, 16.2), 1.8 * u, st, StrokeKind::Middle);
            painter.line_segment([p(12.6, 7.0), p(12.6, 4.2)], st);
            painter.line_segment([p(12.6, 4.2), p(4.2, 4.2)], st);
            painter.line_segment([p(4.2, 4.2), p(4.2, 12.8)], st);
            painter.line_segment([p(4.2, 12.8), p(7.2, 12.8)], st);
        }
        Icon::Check => {
            let st_bold = Stroke::new((2.1 * u).clamp(1.7, 2.5), col);
            painter.line_segment([p(4.2, 10.6), p(8.4, 14.8)], st_bold);
            painter.line_segment([p(8.4, 14.8), p(16.2, 5.8)], st_bold);
        }
        Icon::Close => {
            let st_bold = Stroke::new((1.9 * u).clamp(1.6, 2.3), col);
            painter.line_segment([p(5.2, 5.2), p(14.8, 14.8)], st_bold);
            painter.line_segment([p(14.8, 5.2), p(5.2, 14.8)], st_bold);
        }
        Icon::Edit => {
            painter.line_segment([p(4.6, 15.6), p(5.8, 11.4)], st);
            painter.line_segment([p(5.8, 11.4), p(13.6, 3.8)], st);
            painter.line_segment([p(13.6, 3.8), p(16.4, 6.6)], st);
            painter.line_segment([p(16.4, 6.6), p(8.6, 14.2)], st);
            painter.line_segment([p(8.6, 14.2), p(4.6, 15.6)], st);
        }
        Icon::Gallery => {
            painter.rect_stroke(r(3.6, 3.6, 8.8, 8.8), 1.2 * u, st, StrokeKind::Middle);
            painter.rect_stroke(r(11.2, 3.6, 16.4, 8.8), 1.2 * u, st, StrokeKind::Middle);
            painter.rect_stroke(r(3.6, 11.2, 8.8, 16.4), 1.2 * u, st, StrokeKind::Middle);
            painter.rect_stroke(r(11.2, 11.2, 16.4, 16.4), 1.2 * u, st, StrokeKind::Middle);
        }
        Icon::Trash => {
            painter.line_segment([p(4.2, 6.0), p(15.8, 6.0)], st);
            painter.line_segment([p(7.8, 4.0), p(12.2, 4.0)], st);
            painter.line_segment([p(5.8, 6.0), p(6.6, 16.2)], st);
            painter.line_segment([p(6.6, 16.2), p(13.4, 16.2)], st);
            painter.line_segment([p(13.4, 16.2), p(14.2, 6.0)], st);
            painter.line_segment([p(8.8, 8.8), p(8.8, 13.4)], st_thin);
            painter.line_segment([p(11.2, 8.8), p(11.2, 13.4)], st_thin);
        }
    }
}
