//! Reading the view-model and the generated button table (shared by the egui view and replay).
//!
//! Paths follow rcm/view.py: "/data/…", "/props/…", "/state/<State>", "/enabled/<Event>" are
//! absolute ("/children/<State>" holds the view-model of the component nested in that state); inside a list template a path without a leading "/" is relative to the current
//! item, and "" is the item itself.

use serde_json::{Map, Value};

static NULL: Value = Value::Null;

/// Resolve a binding path against the view-model and the current list item.
pub fn resolve<'a>(path: &str, vm: &'a Value, item: Option<&'a Value>) -> &'a Value {
    if path.is_empty() {
        return item.unwrap_or(&NULL);
    }
    let (base, rest) = if path.starts_with('/') { (vm, path.to_string()) } else { (item.unwrap_or(&NULL), format!("/{path}")) };
    base.pointer(&rest).unwrap_or(&NULL)
}

/// A binding's lookup table `{"map": {...}, "else": ...}` (rcm/view.py): the value as a string
/// (as in a format string) is looked up; without a match the result is "else", or the value.
pub fn lookup<'a>(v: &'a Value, table: &'a Value) -> &'a Value {
    if let Some(r) = table.get("map").and_then(|m| m.get(show(v).as_str())) {
        return r;
    }
    table.get("else").unwrap_or(v)
}

/// A binding is true when its value is truthy, as `Boolean(x)` in QML.
pub fn truthy(v: &Value) -> bool {
    match v {
        Value::Null => false,
        Value::Bool(b) => *b,
        Value::Number(n) => n.as_f64().map(|x| x != 0.0).unwrap_or(false),
        Value::String(s) => !s.is_empty(),
        Value::Array(_) | Value::Object(_) => true,
    }
}

/// How a value appears inside a format string (`String(x)` in QML).
pub fn show(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        Value::Null => String::new(),
        other => other.to_string(),
    }
}

/// `"black ${black} · white ${white}"` with names resolved like paths; `${name:02}` pads with zeros.
pub fn format(fmt: &str, vm: &Value, item: Option<&Value>) -> String {
    let mut out = String::new();
    let mut rest = fmt;
    while let Some(i) = rest.find("${") {
        out.push_str(&rest[..i]);
        let tail = &rest[i + 2..];
        let j = tail.find('}').unwrap_or(tail.len());
        // ${path:02}: zero-padded to 2 digits
        let (name, pad) = match tail[..j].split_once(':') {
            Some((n, w)) => (n, w.trim_start_matches('0').parse::<usize>().unwrap_or(0)),
            None => (&tail[..j], 0),
        };
        let text = show(resolve(name, vm, item));
        for _ in text.chars().count()..pad {
            out.push('0');
        }
        out.push_str(&text);
        rest = tail.get(j + 1..).unwrap_or("");
    }
    out.push_str(rest);
    out
}

/// A button of the view: the event it sends, its context and its `checks`.
/// The context is the view's JSON, where a value may be a binding {"@path": …}.
pub struct Button {
    pub id: &'static str,
    pub event: &'static str,
    pub context: &'static str,
    pub checks: &'static [&'static str],
    /// Defined at the top level of its view (not inside a list template), so a script can press it.
    pub top_level: bool,
    /// The path of the component whose view holds the button ("Workout" for a button inside an
    /// Embed); None for the top view. Its bindings read that component's view-model.
    pub target: Option<&'static str>,
}

/// A pressed button: what the app sends to the host after the frame.
pub struct Press {
    /// The component to send to: None for the top one, "Workout", "Board[3]" (an instance).
    pub target: Option<String>,
    pub event: String,
    pub payload: Value,
}

impl Button {
    /// The part of the top view-model the button's bindings read: the view-model of its component.
    pub fn scope<'a>(&self, vm: &'a Value) -> &'a Value {
        scope_at(vm, self.target)
    }

    /// Whether a script step's target ("Board[3]") is this button's component; a button of a
    /// replicated child has the pattern "Board[*]".
    pub fn targets(&self, target: Option<&str>) -> bool {
        match (self.target, target) {
            (_, None) => true,
            (Some(t), Some(want)) => t == want || matches_pattern(t, want),
            (None, Some(_)) => false,
        }
    }
}

/// The view-model of the component at `path` ("Workout", "Board[3]", "Board[3]/Inner").
pub fn scope_at<'a>(vm: &'a Value, path: Option<&str>) -> &'a Value {
    let mut v = vm;
    for part in path.into_iter().flat_map(|t| t.split('/')) {
        let children = v.get("children");
        v = match part.split_once('[') {
            Some((name, key)) => {
                let key = key.trim_end_matches(']');
                children
                    .and_then(|c| c.get(name))
                    .and_then(Value::as_array)
                    .and_then(|a| a.iter().find(|x| x.get("key").and_then(Value::as_str) == Some(key)))
                    .and_then(|x| x.get("vm"))
                    .unwrap_or(&NULL)
            }
            None => children.and_then(|c| c.get(part)).unwrap_or(&NULL),
        };
    }
    v
}

/// "Board[*]/Inner" matches "Board[3]/Inner".
pub fn matches_pattern(pattern: &str, path: &str) -> bool {
    let (pp, ps): (Vec<&str>, Vec<&str>) = (pattern.split('/').collect(), path.split('/').collect());
    pp.len() == ps.len()
        && pp.iter().zip(&ps).all(|(a, b)| a == b || (a.ends_with("[*]") && b.starts_with(&a[..a.len() - 2]) && b.ends_with(']')))
}

impl Button {

    pub fn enabled(&self, vm: &Value, item: Option<&Value>) -> bool {
        self.checks.iter().all(|p| truthy(resolve(p, vm, item)))
    }

    /// The payload a press sends: the context with bindings resolved.
    pub fn payload(&self, vm: &Value, item: Option<&Value>) -> Value {
        let ctx: Map<String, Value> = serde_json::from_str(self.context).unwrap_or_default();
        Value::Object(
            ctx.into_iter()
                .map(|(k, v)| {
                    let v = match v.get("@path").and_then(Value::as_str) {
                        Some(p) => resolve(p, vm, item).clone(),
                        None => v,
                    };
                    (k, v)
                })
                .collect(),
        )
    }

    /// The context as written in the view (bindings unresolved); used to match script steps.
    pub fn literal_context(&self) -> Value {
        serde_json::from_str(self.context).unwrap_or(Value::Object(Map::new()))
    }
}
