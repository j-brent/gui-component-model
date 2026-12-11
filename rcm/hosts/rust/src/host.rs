//! The host around an engine (written once): port adapters, the view-model, and headless replay.
//! The Rust counterpart of rcm/hosts/cpp/host.cpp without Qt.

use std::collections::{BTreeMap, VecDeque};

use serde::{de::DeserializeOwned, Serialize};
use serde_json::{json, Value};

use crate::engine::{Engine, Error, Res};
use crate::view::Button;

/// What a host needs from an engine, independent of the record and message types.
pub trait Machine {
    fn send(&mut self, name: &str, payload: &Value, source: &str) -> Res<()>;
    fn send_to(&mut self, target: Option<&str>, name: &str, payload: &Value, source: &str) -> Res<()>;
    fn advance(&mut self, ms: i64) -> Res<()>;
    fn view_model(&self) -> Value;
    fn trace(&self) -> &[Value];
    fn has_timers(&self) -> bool;
}

impl<D: Clone + Serialize + DeserializeOwned + 'static, M: 'static> Machine for Engine<D, M> {
    fn send(&mut self, name: &str, payload: &Value, source: &str) -> Res<()> {
        Engine::send(self, name, payload, source)
    }
    fn send_to(&mut self, target: Option<&str>, name: &str, payload: &Value, source: &str) -> Res<()> {
        Engine::send_to(self, target, name, payload, source)
    }
    fn advance(&mut self, ms: i64) -> Res<()> {
        Engine::advance(self, ms)
    }
    fn view_model(&self) -> Value {
        Engine::view_model(self)
    }
    fn trace(&self) -> &[Value] {
        Engine::trace(self)
    }
    fn has_timers(&self) -> bool {
        Engine::has_timers(self)
    }
}

/// An adapter turns a port command (name, payload) into the port events it produces.
pub type Adapter = Box<dyn FnMut(&str, &Value) -> Vec<(String, Value)>>;

pub struct Host {
    engine: Box<dyn Machine>,
    adapters: BTreeMap<String, Adapter>,
    live: bool,
    seen: usize,
    pending: VecDeque<(String, String, Value)>,
    vm: Value,
}

impl Host {
    /// `live`: commands go to the adapters. In replay the script supplies port events instead.
    pub fn new(engine: Box<dyn Machine>, adapters: BTreeMap<String, Adapter>, live: bool) -> Self {
        let mut h = Host { engine, adapters, live, seen: 0, pending: VecDeque::new(), vm: Value::Null };
        h.after();
        h
    }

    pub fn vm(&self) -> &Value {
        &self.vm
    }

    pub fn trace(&self) -> &[Value] {
        self.engine.trace()
    }

    pub fn has_timers(&self) -> bool {
        self.engine.has_timers()
    }

    pub fn send(&mut self, name: &str, payload: &Value) -> Res<()> {
        self.send_to(None, name, payload)
    }

    /// A view intent for the component at `target` (a button inside an embedded child view);
    /// None: every component that accepts it, as for a button of the top view.
    pub fn send_to(&mut self, target: Option<&str>, name: &str, payload: &Value) -> Res<()> {
        let r = self.engine.send_to(target, name, payload, "view");
        self.after();
        r
    }

    pub fn port_event(&mut self, port: &str, ev: &str, payload: &Value) -> Res<()> {
        let r = self.engine.send(&format!("{port}.{ev}"), payload, &format!("port:{port}"));
        self.after();
        r
    }

    pub fn advance(&mut self, ms: i64) -> Res<()> {
        let r = self.engine.advance(ms);
        self.after();
        r
    }

    /// Port events produced by adapters are delivered later, one by one, like a queued signal.
    pub fn pump(&mut self) -> Res<()> {
        for _ in 0..1000 {
            let Some((port, ev, payload)) = self.pending.pop_front() else { return Ok(()) };
            self.port_event(&port, &ev, &payload)?;
        }
        Err(Error("port events do not settle".into()))
    }

    fn after(&mut self) {
        let fresh: Vec<Value> = self.engine.trace()[self.seen..].to_vec();
        self.seen = self.engine.trace().len();
        self.vm = self.engine.view_model();
        if !self.live {
            return;
        }
        for step in fresh {
            for c in step["commands"].as_array().into_iter().flatten() {
                let port = c["port"].as_str().unwrap_or_default().to_string();
                match self.adapters.get_mut(&port) {
                    Some(a) => {
                        for (ev, payload) in a(c["cmd"].as_str().unwrap_or_default(), &c["payload"]) {
                            self.pending.push_back((port.clone(), ev, payload));
                        }
                    }
                    None => eprintln!("[host] no adapter for port {port}"),
                }
            }
        }
    }
}

// ---------------------------------------------------------------- adapters

/// A small xorshift generator; seeded from the platform's entropy at start.
pub struct Rng(u64);

impl Rng {
    pub fn from_entropy() -> Self {
        #[cfg(target_arch = "wasm32")]
        let seed = (js_sys::Math::random() * u64::MAX as f64) as u64;
        #[cfg(not(target_arch = "wasm32"))]
        let seed = {
            use std::hash::{BuildHasher, Hasher};
            let mut h = std::collections::hash_map::RandomState::new().build_hasher();
            h.write_u128(std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_nanos()).unwrap_or(0));
            h.finish()
        };
        Rng(seed | 1)
    }

    pub fn below(&mut self, n: u64) -> u64 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        if n == 0 { 0 } else { x % n }
    }
}

/// The `Random` port: draw{n, of} -> drawn{values: n integers in 0..of}. The same for every app.
pub fn random_adapter() -> Adapter {
    let mut rng = Rng::from_entropy();
    Box::new(move |cmd, p| {
        if cmd != "draw" {
            return vec![];
        }
        let of = p["of"].as_u64().unwrap_or(0);
        let values: Vec<u64> = (0..p["n"].as_u64().unwrap_or(0)).map(|_| rng.below(of)).collect();
        vec![("drawn".to_string(), json!({ "values": values }))]
    })
}

// ---------------------------------------------------------------- replay

/// Plays a script (the JSON form of specs/*/scripts/*.yaml) through the view's button table.
///
/// A view step presses the button (outside list templates) whose event and context match. A
/// button of an embedded child view reads the child's view-model and sends to that child. If
/// the button is disabled (its `checks` are false), the event is sent anyway and must fire
/// nothing; otherwise it is a problem. Port events and time come from the script. Returns the
/// list of problems.
pub fn replay(host: &mut Host, buttons: &[Button], script: &Value) -> Res<Vec<String>> {
    let mut problems = vec![];
    let empty = json!({});
    for (i, st) in script.as_array().into_iter().flatten().enumerate() {
        if let Some(ev) = st.get("view").and_then(Value::as_str) {
            let ctx = st.get("with").filter(|v| !v.is_null()).unwrap_or(&empty);
            let btn = buttons.iter().rfind(|b| b.top_level && b.event == ev && &b.literal_context() == ctx);
            let vm = host.vm().clone();
            match btn {
                Some(b) if b.enabled(b.scope(&vm), None) => host.send_to(b.target, b.event, &b.payload(b.scope(&vm), None))?,
                _ => {
                    host.send_to(btn.and_then(|b| b.target), ev, ctx)?;
                    let fired = host.trace().last().map(|s| !s["fired"].as_array().map(Vec::is_empty).unwrap_or(true));
                    if let (Some(b), Some(true)) = (btn, fired) {
                        problems.push(format!("script step {i}: button {} was disabled, but {ev} fired", b.id));
                    }
                }
            }
        } else if let Some(p) = st.get("port").and_then(Value::as_str) {
            let (port, ev) = p.split_once('.').unwrap_or((p, ""));
            host.port_event(port, ev, st.get("with").unwrap_or(&empty))?;
        } else if let Some(ms) = st.get("advance").and_then(Value::as_i64) {
            host.advance(ms)?;
        }
    }
    Ok(problems)
}

/// `--show-after SCRIPT.json`: play a script without adapters, then return the host so the app
/// opens its window in that state (used for screenshots). None when the option is absent.
pub fn scripted_host(
    args: &[String],
    make_engine: impl FnOnce() -> Res<Box<dyn Machine>>,
    buttons: &[Button],
) -> Option<Res<Host>> {
    let path = args.iter().position(|a| a == "--show-after").and_then(|i| args.get(i + 1))?;
    Some((|| {
        let text = std::fs::read_to_string(path).map_err(|e| Error(format!("{path}: {e}")))?;
        let script: Value = serde_json::from_str(&text).map_err(|e| Error(format!("{path}: {e}")))?;
        let mut host = Host::new(make_engine()?, BTreeMap::new(), false);
        replay(&mut host, buttons, &script)?;
        Ok(host)
    })())
}

/// Command line shared by generated apps. With `--replay SCRIPT.json --trace-out OUT.jsonl` it
/// runs headless and returns the exit code; otherwise it returns None and the app opens its window.
///
/// `--live-headless`: start with the real adapters and no window, deliver the port events they
/// produce, print the view-model as JSON and exit (a smoke test of the adapters).
pub fn run_cli(
    args: &[String],
    make_engine: impl FnOnce() -> Res<Box<dyn Machine>>,
    adapters: impl FnOnce() -> BTreeMap<String, Adapter>,
    buttons: &[Button],
) -> Option<i32> {
    let opt = |k: &str| args.iter().position(|a| a == k).and_then(|i| args.get(i + 1)).cloned();
    if args.iter().any(|a| a == "--live-headless") {
        let run = || -> Res<Value> {
            let mut host = Host::new(make_engine()?, adapters(), true);
            host.pump()?;
            Ok(host.vm().clone())
        };
        return Some(match run() {
            Ok(vm) => {
                println!("{vm}");
                0
            }
            Err(e) => {
                eprintln!("live run failed: {e}");
                2
            }
        });
    }
    let script_path = opt("--replay")?;
    let out_path = opt("--trace-out").unwrap_or_else(|| "trace.jsonl".into());
    let run = || -> Result<Vec<String>, String> {
        let text = std::fs::read_to_string(&script_path).map_err(|e| format!("{script_path}: {e}"))?;
        let script: Value = serde_json::from_str(&text).map_err(|e| format!("{script_path}: {e}"))?;
        let mut host = Host::new(make_engine().map_err(|e| e.0)?, BTreeMap::new(), false);
        let res = replay(&mut host, buttons, &script);
        let lines: String = host.trace().iter().map(|s| format!("{s}\n")).collect();
        std::fs::write(&out_path, lines).map_err(|e| format!("{out_path}: {e}"))?;
        res.map_err(|e| e.0)
    };
    Some(match run() {
        Ok(p) if p.is_empty() => 0,
        Ok(p) => {
            for x in p {
                eprintln!("{x}");
            }
            1
        }
        Err(e) => {
            eprintln!("replay failed: {e}");
            2
        }
    })
}
