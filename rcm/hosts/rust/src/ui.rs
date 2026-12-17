//! egui helpers for generated views, and the eframe app that runs one (feature `egui`).
//!
//! A generated view is a plain function `fn(&mut Ui, &vm, &mut Vec<Press>)`. It is immediate
//! mode: every frame it reads the current view-model and collects the events of the buttons
//! pressed (with the component they are for). The app sends them to the host after the frame.

pub use eframe;
use eframe::egui::{self, Color32, RichText, Stroke, Ui, Vec2};
use serde_json::Value;

use crate::host::Host;
use crate::view::{Button, Press};

pub type ViewFn = fn(&mut Ui, &Value, &mut Vec<Press>);

pub const BACKGROUND: Color32 = Color32::from_rgb(0xf6, 0xf1, 0xf7);
pub const INK: Color32 = Color32::from_rgb(0x22, 0x16, 0x2a);
pub const MUTED: Color32 = Color32::from_rgb(0x6b, 0x5a, 0x74);
pub const PLACEHOLDER: Color32 = Color32::from_rgb(0x8a, 0x7a, 0x92);
pub const ACCENT: Color32 = Color32::from_rgb(0x6d, 0x3f, 0x8f);
/// Background of a simulator panel: the simulated environment, not part of the app.
pub const SIM_BACKGROUND: Color32 = Color32::from_rgb(0xe6, 0xee, 0xeb);

/// Text with a catalog variant: h2, h3, caption, or body (anything else).
pub fn text(ui: &mut Ui, s: &str, variant: &str) {
    let t = RichText::new(s);
    let t = match variant {
        "h2" => t.size(28.0).strong().color(INK),
        "h3" => t.size(19.0).strong().color(INK),
        "caption" => t.size(13.0).color(MUTED),
        _ => t.size(15.0).color(INK),
    };
    ui.label(t);
}

/// Text with a catalog variant and an explicit colour (the optional `color` of Text).
pub fn text_coloured(ui: &mut Ui, s: &str, variant: &str, colour: Color32) {
    let t = RichText::new(s);
    let t = match variant {
        "h2" => t.size(28.0).strong(),
        "h3" => t.size(19.0).strong(),
        "caption" => t.size(13.0),
        _ => t.size(15.0),
    };
    ui.label(t.color(colour));
}

/// "#rrggbb" as a colour; None for anything else (a palette name, resolved by the view).
pub fn hex(s: &str) -> Option<Color32> {
    let h = s.strip_prefix('#')?;
    if h.len() != 6 {
        return None;
    }
    let c = |i: usize| u8::from_str_radix(&h[i..i + 2], 16).ok();
    Some(Color32::from_rgb(c(0)?, c(2)?, c(4)?))
}

/// The generic Box: a rectangle with optional fill, border and radius, holding its children
/// in a column. With a size it has that fixed size and centres its content; without, it wraps
/// its content with a margin, as the QML targets do, centred in a column (`salt` remembers its
/// width, as `centered_row` does) or placed in turn in a row.
pub fn boxed(ui: &mut Ui, salt: Option<&str>, fill: Option<Color32>, border: Option<Color32>, radius: f32,
             size: Option<Vec2>, add: impl FnOnce(&mut Ui)) {
    let stroke = border.map(|c| Stroke::new(2.0, c)).unwrap_or(Stroke::NONE);
    match size {
        Some(sz) => {
            // a radius of half the size or more makes a circle (or a pill), as in the QML targets
            let radius = radius.min(sz.x.min(sz.y) / 2.0);
            let id = ui.next_auto_id().with("boxed");
            let (rect, _) = ui.allocate_exact_size(sz, egui::Sense::hover());
            let p = ui.painter();
            p.rect_filled(rect, radius, fill.unwrap_or(Color32::TRANSPARENT));
            p.rect_stroke(rect, radius, stroke, egui::StrokeKind::Inside);
            // the content is centred vertically by the height it had in the previous frame
            let last: f32 = ui.ctx().data(|d| d.get_temp(id)).unwrap_or(0.0);
            let top = ((sz.y - last) / 2.0).max(0.0);
            let inner = egui::Rect::from_min_size(rect.min + Vec2::new(0.0, top), Vec2::new(sz.x, sz.y - top));
            let b = egui::UiBuilder::new().max_rect(inner).layout(egui::Layout::top_down(egui::Align::Center));
            // a child ui that does not move the parent's cursor: the box has taken its space already
            let mut child = ui.new_child(b);
            child.spacing_mut().item_spacing.y = 2.0;
            add(&mut child);
            let h = child.min_rect().height();
            if (h - last).abs() > 0.5 {
                ui.ctx().data_mut(|d| d.insert_temp(id, h));
                ui.ctx().request_repaint();
            }
        }
        None => {
            let frame = egui::Frame::new()
                .corner_radius(radius)
                .fill(fill.unwrap_or(Color32::TRANSPARENT))
                .stroke(stroke)
                .inner_margin(egui::Margin::symmetric(12, 10));
            let draw = |ui: &mut Ui| {
                frame.show(ui, |ui| {
                    ui.vertical(add);
                });
            };
            match salt {
                Some(s) => centered_row(ui, s, draw),
                None => draw(ui),
            }
        }
    }
}

/// The Stage: an area of fixed size whose children are not laid out but placed by `place` at
/// their own x, y from its top-left corner. The corner is kept in the context while the
/// children are drawn, so the root of an embedded view placed in the Stage finds it too.
pub fn stage(ui: &mut Ui, salt: Option<&str>, size: Vec2, fill: Option<Color32>, add: impl FnOnce(&mut Ui)) {
    let draw = |ui: &mut Ui| {
        let (rect, _) = ui.allocate_exact_size(size, egui::Sense::hover());
        ui.painter().rect_filled(rect, 0.0, fill.unwrap_or(Color32::TRANSPARENT));
        let key = egui::Id::unique("rcm.stage.origin");
        let outer: Option<egui::Pos2> = ui.ctx().data(|d| d.get_temp(key));
        ui.ctx().data_mut(|d| d.insert_temp(key, rect.min));
        let b = egui::UiBuilder::new().max_rect(rect).layout(egui::Layout::top_down(egui::Align::Min));
        let mut child = ui.new_child(b);
        child.set_clip_rect(rect.intersect(ui.clip_rect()));
        add(&mut child);
        ui.ctx().data_mut(|d| {
            if let Some(p) = outer {
                d.insert_temp(key, p);
            } else {
                d.remove::<egui::Pos2>(key);
            }
        });
    };
    match salt {
        Some(s) => centered_row(ui, s, draw),
        None => draw(ui),
    }
}

/// Draws `add` with its top-left corner at x, y from the corner of the Stage being drawn (outside a
/// Stage: from the top-left of the ui). It does not move the cursor: placed children may overlap.
pub fn place(ui: &mut Ui, x: f32, y: f32, add: impl FnOnce(&mut Ui)) {
    let origin = ui.ctx().data(|d| d.get_temp::<egui::Pos2>(egui::Id::unique("rcm.stage.origin"))).unwrap_or(ui.max_rect().min);
    let rect = egui::Rect::from_min_size(origin + Vec2::new(x, y), Vec2::splat(10_000.0));
    let mut child = ui.new_child(egui::UiBuilder::new().max_rect(rect).layout(egui::Layout::top_down(egui::Align::Min)));
    add(&mut child);
}

pub fn placeholder(ui: &mut Ui, s: &str) {
    ui.label(RichText::new(s).italics().color(PLACEHOLDER));
}

/// What a button shows: a text label, or a box of fixed size (a colour peg, for example).
pub enum Content<'a> {
    Label(&'a str),
    Boxed { fill: Option<Color32>, border: Option<Color32>, radius: f32, size: Vec2 },
}

/// Draws a button of the view and, when it is pressed, records the event its table entry sends.
pub fn button(ui: &mut Ui, b: &Button, vm: &Value, item: Option<&Value>, content: Content, variant: &str,
              out: &mut Vec<Press>) {
    let enabled = b.enabled(vm, item);
    let resp = match content {
        Content::Label(s) => {
            let mut w = egui::Button::new(RichText::new(s).size(15.0)).min_size(Vec2::new(0.0, 32.0));
            match variant {
                "primary" => w = w.fill(ACCENT).stroke(Stroke::NONE),
                "borderless" => w = w.frame(false),
                _ => {}
            }
            let r = if variant == "primary" {
                ui.scope(|ui| {
                    ui.visuals_mut().override_text_color = Some(Color32::WHITE);
                    ui.add_enabled(enabled, w)
                })
                .inner
            } else {
                ui.add_enabled(enabled, w)
            };
            r
        }
        Content::Boxed { fill, border, radius, size } => {
            let r = ui.add_enabled(enabled, egui::Button::new("").min_size(size + Vec2::splat(16.0)));
            let dim = |c: Color32| if enabled { c } else { c.gamma_multiply(0.35) };
            let rect = egui::Rect::from_center_size(r.rect.center(), size);
            let radius = radius.min(size.x.min(size.y) / 2.0);
            ui.painter().rect_filled(rect, radius, dim(fill.unwrap_or(Color32::TRANSPARENT)));
            if let Some(b) = border {
                ui.painter().rect_stroke(rect, radius, Stroke::new(2.0, dim(b)), egui::StrokeKind::Inside);
            }
            r
        }
    };
    if resp.clicked() {
        out.push(Press { target: b.target.map(String::from), event: b.event.to_string(), payload: b.payload(vm, item) });
    }
}

/// A TextField (an opaque leaf): the toolkit's text input, showing `text`. When the user changes
/// it, the entry's event is sent with the whole new text; a change that comes from the model is
/// only shown. Its `checks` make it read-only.
#[allow(clippy::too_many_arguments)]
pub fn text_field(ui: &mut Ui, b: &Button, vm: &Value, item: Option<&Value>, text: &str, multiline: bool,
                  width: f32, height: f32, hint: &str, out: &mut Vec<Press>) {
    let enabled = b.enabled(vm, item);
    let mut buf = text.to_string();
    let edit = if multiline {
        egui::TextEdit::multiline(&mut buf).min_size(Vec2::new(0.0, height))
    } else {
        egui::TextEdit::singleline(&mut buf)
    };
    let edit = edit.id_salt(b.id).hint_text(hint).desired_width(width).font(egui::FontId::proportional(15.0));
    let resp = ui.add_enabled(enabled, edit);
    if resp.changed() && buf != text {
        out.push(Press { target: b.target.map(String::from), event: b.event.to_string(), payload: b.payload_typed(vm, item, &buf) });
    }
}

/// A button held down, as on a watch: `press` is sent when the pointer goes down on it (or its
/// key is pressed), `release` when it is let go. Key auto-repeat is ignored.
pub fn hold_button(ui: &mut Ui, press: &Button, release: &Button, key: Option<egui::Key>, vm: &Value,
                   item: Option<&Value>, label: &str, variant: &str, out: &mut Vec<Press>) {
    let enabled = press.enabled(vm, item);
    let id = ui.make_persistent_id(("hold", press.id));
    let was: bool = ui.ctx().data(|d| d.get_temp(id)).unwrap_or(false);
    let mut w = egui::Button::new(RichText::new(label).size(15.0)).min_size(Vec2::new(44.0, 44.0));
    if was {
        w = w.fill(ACCENT.gamma_multiply(0.35));
    } else if variant == "primary" {
        w = w.fill(ACCENT);
    }
    let resp = ui.add_enabled(enabled, w);
    let mut down = was;
    if enabled && resp.is_pointer_button_down_on() {
        down = true;
    } else if !ui.input(|i| i.pointer.any_down()) && !key_held(ui, key) {
        down = false;
    }
    if let Some(k) = key {
        ui.input(|i| {
            for e in &i.events {
                if let egui::Event::Key { key: kk, pressed, repeat: false, .. } = e {
                    if *kk == k && enabled {
                        down = *pressed;
                    }
                }
            }
        });
    }
    if down != was {
        let b = if down { press } else { release };
        out.push(Press { target: b.target.map(String::from), event: b.event.to_string(), payload: b.payload(vm, item) });
        ui.ctx().data_mut(|d| d.insert_temp(id, down));
    }
}

/// One shape a Canvas draws: an ellipse or a rectangle, its box in canvas pixels, its colours
/// and the width of its outline (drawn inside the box, as in the QML targets).
pub struct CanvasShape {
    pub ellipse: bool,
    pub x: f32,
    pub y: f32,
    pub w: f32,
    pub h: f32,
    pub fill: Color32,
    pub stroke: Color32,
    pub line: f32,
}

/// The Canvas: positioned shapes, bottom to top, clipped to its box, and the pointer as events.
/// The pointer going down on the canvas sends `press`, moving while down sends `move`, and
/// letting go (anywhere) sends `release`, each with {x, y} in canvas pixels, rounded.
pub fn canvas(ui: &mut Ui, size: Vec2, background: Color32, shapes: &[CanvasShape],
              events: [Option<&Button>; 3], out: &mut Vec<Press>) {
    let (rect, resp) = ui.allocate_exact_size(size, egui::Sense::click_and_drag());
    let p = ui.painter_at(rect);
    p.rect_filled(rect, 0.0, background);
    for s in shapes {
        let r = egui::Rect::from_min_size(rect.min + Vec2::new(s.x, s.y), Vec2::new(s.w.max(0.0), s.h.max(0.0)));
        let stroke = Stroke::new(s.line, s.stroke);
        if s.ellipse {
            // a polygon close to the ellipse, its outline centred half a line inside the box
            let (c, rx, ry) = (r.center(), (s.w - s.line).max(0.0) / 2.0, (s.h - s.line).max(0.0) / 2.0);
            let pts: Vec<egui::Pos2> = (0..64)
                .map(|i| {
                    let a = i as f32 / 64.0 * std::f32::consts::TAU;
                    c + Vec2::new(rx * a.cos(), ry * a.sin())
                })
                .collect();
            p.add(egui::Shape::convex_polygon(pts, s.fill, stroke));
        } else {
            p.rect(r, 0.0, s.fill, stroke, egui::StrokeKind::Inside);
        }
    }
    p.rect_stroke(rect, 0.0, Stroke::new(1.0, Color32::from_rgb(0xd9, 0xcf, 0xe0)), egui::StrokeKind::Inside);
    // the pointer: down on the canvas starts a gesture, which ends when it goes up anywhere
    let id = resp.id.with("canvas-down");
    let was: bool = ui.ctx().data(|d| d.get_temp(id)).unwrap_or(false);
    let (pressed, released, pos, delta) =
        ui.input(|i| (i.pointer.primary_pressed(), i.pointer.primary_released(), i.pointer.latest_pos(), i.pointer.delta()));
    let phase = match pos {
        Some(at) if pressed && !was && rect.contains(at) => Some(0),
        Some(_) if was && released => Some(2),
        Some(_) if was && delta != Vec2::ZERO => Some(1),
        _ => None,
    };
    if let (Some(k), Some(at)) = (phase, pos) {
        ui.ctx().data_mut(|d| d.insert_temp(id, k != 2));
        if let Some(b) = events[k] {
            let xy = serde_json::json!({"x": (at.x - rect.min.x).round() as i64, "y": (at.y - rect.min.y).round() as i64});
            out.push(Press { target: b.target.map(String::from), event: b.event.to_string(), payload: xy });
        }
    }
}

fn key_held(ui: &Ui, key: Option<egui::Key>) -> bool {
    key.map(|k| ui.input(|i| i.key_down(k))).unwrap_or(false)
}

/// A row centred in the space available. egui lays out in one pass, so the row's width is
/// remembered from the previous frame (and a new frame is requested when it changes).
pub fn centered_row(ui: &mut Ui, salt: &str, add: impl FnOnce(&mut Ui)) {
    let id = ui.make_persistent_id(salt);
    let w: f32 = ui.ctx().data(|d| d.get_temp(id)).unwrap_or(0.0);
    let avail = ui.available_width();
    ui.horizontal(|ui| {
        ui.add_space(((avail - w) / 2.0).max(0.0));
        let r = ui.scope(add).response;
        let nw = r.rect.width();
        if (nw - w).abs() > 0.5 {
            ui.ctx().data_mut(|d| d.insert_temp(id, nw));
            ui.ctx().request_repaint();
        }
    });
}

/// The app: a host, a generated view, and a real-time clock that calls `advance`. With a
/// simulator, its panel (generated from the simulator's own view) is shown at the right.
pub struct App {
    host: Host,
    view: ViewFn,
    sim_view: Option<ViewFn>,
    start: Option<f64>,
    clock_ms: i64,
    error: Option<String>,
}

impl App {
    pub fn new(host: Host, view: ViewFn) -> Self {
        App { host, view, sim_view: None, start: None, clock_ms: 0, error: None }
    }

    pub fn with_sim(host: Host, view: ViewFn, sim_view: ViewFn) -> Self {
        App { host, view, sim_view: Some(sim_view), start: None, clock_ms: 0, error: None }
    }

    fn check(&mut self, r: crate::engine::Res<()>) {
        if let Err(e) = r {
            eprintln!("[host] {e}");
            self.error = Some(e.0);
        }
    }
}

impl eframe::App for App {
    fn ui(&mut self, ui: &mut Ui, _frame: &mut eframe::Frame) {
        let now = ui.ctx().input(|i| i.time);
        let start = *self.start.get_or_insert(now);
        let ms = ((now - start) * 1000.0) as i64;
        if ms > self.clock_ms {
            let r = self.host.advance(ms - self.clock_ms);
            self.check(r);
            self.clock_ms = ms;
        }
        let r = self.host.pump();
        self.check(r);
        self.host.forget_old_steps(5000, 200);
        let mut sent = vec![];
        let mut sim_sent = vec![];
        if let Some(sim_view) = self.sim_view {
            let frame = egui::Frame::central_panel(ui.style()).fill(SIM_BACKGROUND);
            egui::Panel::right("simulator").exact_size(380.0).resizable(false).frame(frame).show(ui, |ui| {
                egui::ScrollArea::vertical().auto_shrink([false, false]).show(ui, |ui| {
                    ui.add_space(16.0);
                    sim_view(ui, self.host.sim_vm(), &mut sim_sent);
                    ui.add_space(16.0);
                });
            });
        }
        let frame = egui::Frame::central_panel(ui.style()).fill(BACKGROUND);
        egui::CentralPanel::default().frame(frame).show(ui, |ui| {
            egui::ScrollArea::vertical().auto_shrink([false, false]).show(ui, |ui| {
                ui.add_space(16.0);
                (self.view)(ui, self.host.vm(), &mut sent);
                if let Some(e) = &self.error {
                    ui.colored_label(Color32::DARK_RED, e);
                }
                ui.add_space(16.0);
            });
        });
        for p in sent {
            let r = self.host.send_to(p.target.as_deref(), &p.event, &p.payload);
            self.check(r);
            let r = self.host.pump();
            self.check(r);
            ui.ctx().request_repaint();
        }
        for p in sim_sent {
            let r = self.host.sim_send(&p.event, &p.payload);
            self.check(r);
            let r = self.host.pump();
            self.check(r);
            ui.ctx().request_repaint();
        }
        // the clock ticks every 50 ms, like the Qt hosts' timer
        ui.ctx().request_repaint_after(std::time::Duration::from_millis(50));
    }
}

fn setup(ctx: &egui::Context) {
    ctx.set_theme(egui::Theme::Light);
    // the spacing of the QML targets: 8 px within a row, 10 px between rows
    ctx.style_mut_of(egui::Theme::Light, |s| s.spacing.item_spacing = egui::vec2(8.0, 10.0));
}

/// Opens a window running the app.
#[cfg(not(target_arch = "wasm32"))]
pub fn run_native(title: &str, host: Host, view: ViewFn) -> eframe::Result {
    run_native_app(title, [420.0, 680.0], App::new(host, view))
}

/// Opens a window running the app, with the simulator's panel at the right (live mode).
#[cfg(not(target_arch = "wasm32"))]
pub fn run_native_with_sim(title: &str, host: Host, view: ViewFn, sim_view: ViewFn) -> eframe::Result {
    run_native_app(title, [800.0, 680.0], App::with_sim(host, view, sim_view))
}

#[cfg(not(target_arch = "wasm32"))]
fn run_native_app(title: &str, size: [f32; 2], app: App) -> eframe::Result {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default().with_inner_size(size).with_title(title),
        ..Default::default()
    };
    eframe::run_native(title, options, Box::new(move |cc| {
        setup(&cc.egui_ctx);
        Ok(Box::new(app))
    }))
}

/// Starts the app in the canvas with id `canvas_id` of the current web page.
#[cfg(target_arch = "wasm32")]
pub fn start_web(canvas_id: &'static str, host: Host, view: ViewFn) {
    start_web_app(canvas_id, App::new(host, view));
}

/// Starts the app with the simulator's panel at the right (live mode) in the canvas `canvas_id`.
#[cfg(target_arch = "wasm32")]
pub fn start_web_with_sim(canvas_id: &'static str, host: Host, view: ViewFn, sim_view: ViewFn) {
    start_web_app(canvas_id, App::with_sim(host, view, sim_view));
}

#[cfg(target_arch = "wasm32")]
fn start_web_app(canvas_id: &'static str, app: App) {
    use wasm_bindgen::JsCast;
    wasm_bindgen_futures::spawn_local(async move {
        let canvas = web_sys::window()
            .and_then(|w| w.document())
            .and_then(|d| d.get_element_by_id(canvas_id))
            .and_then(|e| e.dyn_into::<web_sys::HtmlCanvasElement>().ok())
            .expect("the page has a canvas with the given id");
        let runner = eframe::WebRunner::new();
        let r = runner
            .start(canvas, eframe::WebOptions::default(), Box::new(move |cc| {
                setup(&cc.egui_ctx);
                Ok(Box::new(app))
            }))
            .await;
        if let Err(e) = r {
            web_sys::console::error_1(&e);
        }
    });
}
