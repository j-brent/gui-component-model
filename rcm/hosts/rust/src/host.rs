//! The host around an engine (written once): port adapters, the loopback to a simulator
//! component, the view-model, and headless replay.
//! The Rust counterpart of rcm/hosts/cpp/host.cpp without Qt.

use std::collections::{BTreeMap, BTreeSet, VecDeque};

use serde::{de::DeserializeOwned, Serialize};
use serde_json::{json, Value};

use crate::engine::{Engine, Error, Res};
use crate::view::{scope_at, Button};

/// What a host needs from an engine, independent of the record and message types.
pub trait Machine {
    fn send(&mut self, name: &str, payload: &Value, source: &str) -> Res<()>;
    fn send_to(&mut self, target: Option<&str>, name: &str, payload: &Value, source: &str) -> Res<()>;
    fn advance(&mut self, ms: i64) -> Res<()>;
    fn view_model(&self) -> Value;
    fn trace(&self) -> &[Value];
    fn forget_trace(&mut self, n: usize);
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
    fn forget_trace(&mut self, n: usize) {
        Engine::forget_trace(self, n)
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
    /// Port events waiting for delivery: (to the simulator?, port, event, payload).
    pending: VecDeque<(bool, String, String, Value)>,
    vm: Value,
    sim: Option<Box<dyn Machine>>,
    loop_ports: BTreeSet<String>,
    sim_seen: usize,
    sim_vm: Value,
    /// "port.cmd" of commands that had neither a simulator nor an adapter.
    pub dropped: Vec<String>,
}

impl Host {
    /// `live`: commands go to the adapters. In replay the script supplies port events instead.
    pub fn new(engine: Box<dyn Machine>, adapters: BTreeMap<String, Adapter>, live: bool) -> Self {
        let mut h = Host {
            engine,
            adapters,
            live,
            seen: 0,
            pending: VecDeque::new(),
            vm: Value::Null,
            sim: None,
            loop_ports: BTreeSet::new(),
            sim_seen: 0,
            sim_vm: Value::Null,
            dropped: vec![],
        };
        h.after();
        h
    }

    /// Live mode with a simulator component, wired as in rcm/loopback.py: commands on the
    /// simulator's ports (`loop_ports`) go to the other component as port events of the same
    /// name; the app's other commands go to its adapters. One first-in-first-out queue; the
    /// app's commands are collected first, then the simulator's; time passes in slices of at
    /// most 50 ms, the app's timers first.
    pub fn with_sim(engine: Box<dyn Machine>, sim: Box<dyn Machine>, loop_ports: &[&str],
                    adapters: BTreeMap<String, Adapter>) -> Self {
        let mut h = Host {
            engine,
            adapters,
            live: true,
            seen: 0,
            pending: VecDeque::new(),
            vm: Value::Null,
            sim: Some(sim),
            loop_ports: loop_ports.iter().map(|p| p.to_string()).collect(),
            sim_seen: 0,
            sim_vm: Value::Null,
            dropped: vec![],
        };
        h.after();
        h
    }

    pub fn vm(&self) -> &Value {
        &self.vm
    }

    /// An interactive session can run for hours (the watch's stopwatch takes 100 steps a
    /// second): once a trace holds more than `limit` steps, keep only the last `keep`. The
    /// steps already collected are the only ones dropped, so the wiring is unaffected.
    pub fn forget_old_steps(&mut self, limit: usize, keep: usize) {
        let n = self.engine.trace().len();
        if n > limit && self.seen == n {
            self.engine.forget_trace(n - keep);
            self.seen = keep;
        }
        if let Some(sim) = self.sim.as_mut() {
            let n = sim.trace().len();
            if n > limit && self.sim_seen == n {
                sim.forget_trace(n - keep);
                self.sim_seen = keep;
            }
        }
    }

    /// The simulator's view-model (Null without a simulator).
    pub fn sim_vm(&self) -> &Value {
        &self.sim_vm
    }

    pub fn has_sim(&self) -> bool {
        self.sim.is_some()
    }

    pub fn trace(&self) -> &[Value] {
        self.engine.trace()
    }

    pub fn sim_trace(&self) -> &[Value] {
        self.sim.as_ref().map(|s| s.trace()).unwrap_or(&[])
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

    /// A button of the simulation panel.
    pub fn sim_send(&mut self, name: &str, payload: &Value) -> Res<()> {
        let r = match self.sim.as_mut() {
            Some(s) => s.send(name, payload, "view"),
            None => Err(Error("no simulator".into())),
        };
        self.after();
        r
    }

    pub fn port_event(&mut self, port: &str, ev: &str, payload: &Value) -> Res<()> {
        let r = self.engine.send(&format!("{port}.{ev}"), payload, &format!("port:{port}"));
        self.after();
        r
    }

    pub fn advance(&mut self, ms: i64) -> Res<()> {
        if self.sim.is_none() {
            let r = self.engine.advance(ms);
            self.after();
            return r;
        }
        let mut left = ms;
        while left > 0 {
            let k = left.min(50);
            self.engine.advance(k)?;
            if let Some(s) = self.sim.as_mut() {
                s.advance(k)?;
            }
            left -= k;
            self.after();
            self.pump()?;
        }
        Ok(())
    }

    /// Port events produced by adapters (or by the simulator) are delivered later, one by
    /// one, like a queued signal.
    pub fn pump(&mut self) -> Res<()> {
        for _ in 0..10000 {
            let Some((to_sim, port, ev, payload)) = self.pending.pop_front() else { return Ok(()) };
            let (name, src) = (format!("{port}.{ev}"), format!("port:{port}"));
            let r = match (to_sim, self.sim.as_mut()) {
                (true, Some(s)) => s.send(&name, &payload, &src),
                _ => self.engine.send(&name, &payload, &src),
            };
            self.after();
            r?;
        }
        Err(Error("port events do not settle".into()))
    }

    fn after(&mut self) {
        self.vm = self.engine.view_model();
        if let Some(s) = &self.sim {
            self.sim_vm = s.view_model();
        }
        if !self.live {
            self.seen = self.engine.trace().len();
            return;
        }
        let fresh: Vec<Value> = self.engine.trace()[self.seen..].to_vec();
        self.seen = self.engine.trace().len();
        for step in fresh {
            for c in step["commands"].as_array().into_iter().flatten() {
                let port = c["port"].as_str().unwrap_or_default().to_string();
                let cmd = c["cmd"].as_str().unwrap_or_default().to_string();
                if self.sim.is_some() && self.loop_ports.contains(&port) {
                    self.pending.push_back((true, port, cmd, c["payload"].clone()));
                    continue;
                }
                match self.adapters.get_mut(&port) {
                    Some(a) => {
                        for (ev, payload) in a(&cmd, &c["payload"]) {
                            self.pending.push_back((false, port.clone(), ev, payload));
                        }
                    }
                    None => {
                        eprintln!("[host] no adapter for port {port}; command {cmd} dropped");
                        self.dropped.push(format!("{port}.{cmd}"));
                    }
                }
            }
        }
        let Some(sim) = &self.sim else { return };
        let fresh: Vec<Value> = sim.trace()[self.sim_seen..].to_vec();
        self.sim_seen = sim.trace().len();
        for step in fresh {
            for c in step["commands"].as_array().into_iter().flatten() {
                let port = c["port"].as_str().unwrap_or_default().to_string();
                let cmd = c["cmd"].as_str().unwrap_or_default().to_string();
                if self.loop_ports.contains(&port) {
                    self.pending.push_back((false, port, cmd, c["payload"].clone()));
                } else {
                    eprintln!("[host] the simulator sent {port}.{cmd}, which is not a looped port");
                    self.dropped.push(format!("{port}.{cmd}"));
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

/// The `Random` port: draw{n, of} -> drawn{values: n integers in 0..of}, and
/// shuffle{n} -> shuffled{order: a permutation of 0..n-1}. The same for every app.
pub fn random_adapter() -> Adapter {
    let mut rng = Rng::from_entropy();
    Box::new(move |cmd, p| {
        if cmd == "shuffle" {
            // shuffle{n} -> shuffled{order: a permutation of 0..n-1} (Fisher-Yates)
            let n = p["n"].as_u64().unwrap_or(0);
            let mut order: Vec<u64> = (0..n).collect();
            for i in (1..order.len()).rev() {
                let j = rng.below(i as u64 + 1) as usize;
                order.swap(i, j);
            }
            return vec![("shuffled".to_string(), json!({ "order": order }))];
        }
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
            let target = st.get("target").and_then(Value::as_str);
            let btn = buttons
                .iter()
                .rfind(|b| b.top_level && b.event == ev && b.fits_step(ctx) && b.targets(target));
            // a button in a list template sends what its item binds: the step gives that payload
            let templated = buttons.iter().rfind(|b| !b.top_level && b.event == ev && b.targets(target));
            let vm = host.vm().clone();
            let to = |b: &Button| target.or(b.target);
            match (btn, templated) {
                (Some(b), _) if b.enabled(scope_at(&vm, to(b)), None) => {
                    host.send_to(to(b), b.event, &b.step_payload(scope_at(&vm, to(b)), None, ctx))?
                }
                (None, Some(b)) => host.send_to(to(b), ev, ctx)?,
                _ => {
                    host.send_to(target.or(btn.and_then(|b| b.target)), ev, ctx)?;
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

/// Plays a live script against the simulator (the JSON form of specs/*/live/*.yaml): `view`
/// presses a button of the app's view, `sim` a button of the simulation panel (both must be
/// enabled), `advance` lets time pass; after each step the port events are delivered.
pub fn live_script(host: &mut Host, buttons: &[Button], sim_buttons: &[Button], script: &Value) -> Res<Vec<String>> {
    let mut problems = vec![];
    let empty = json!({});
    host.pump()?;
    for (i, st) in script.as_array().into_iter().flatten().enumerate() {
        let ctx = st.get("with").filter(|v| !v.is_null()).unwrap_or(&empty);
        for (key, table, is_sim) in [("view", buttons, false), ("sim", sim_buttons, true)] {
            let Some(ev) = st.get(key).and_then(Value::as_str) else { continue };
            let target = st.get("target").and_then(Value::as_str);
            let btn = table
                .iter()
                .rfind(|b| b.top_level && b.event == ev && b.fits_step(ctx) && b.targets(target));
            // a button in a list template (a row's Open, say) sends what its item binds: the step gives
            // that payload, as in `replay`
            let templated = table.iter().rfind(|b| !b.top_level && b.event == ev && b.targets(target));
            let vm = if is_sim { host.sim_vm().clone() } else { host.vm().clone() };
            match btn {
                None if templated.is_some() => {
                    let to = target.or(templated.and_then(|b| b.target));
                    if is_sim {
                        host.sim_send(ev, ctx)?;
                    } else {
                        host.send_to(to, ev, ctx)?;
                    }
                }
                Some(b) if b.enabled(scope_at(&vm, target.or(b.target)), None) => {
                    let payload = b.step_payload(scope_at(&vm, target.or(b.target)), None, ctx);
                    if is_sim {
                        host.sim_send(b.event, &payload)?;
                    } else {
                        host.send_to(target.or(b.target), b.event, &payload)?;
                    }
                }
                Some(b) => problems.push(format!("script step {i}: button {} is disabled", b.id)),
                // a button in a list template sends what its item binds: the step gives that payload
                None => match table.iter().rfind(|b| !b.top_level && b.event == ev && b.targets(target)) {
                    Some(b) if !is_sim => host.send_to(target.or(b.target), ev, ctx)?,
                    _ => problems.push(format!("script step {i}: no button sends {ev} {ctx}")),
                },
            }
        }
        if let Some(ms) = st.get("advance").and_then(Value::as_i64) {
            host.advance(ms)?;
        }
        host.pump()?;
    }
    Ok(problems)
}

/// Command line of a generated app with a simulator: `--live-script SCRIPT.json --trace-out
/// APP.jsonl --sim-trace-out SIM.jsonl` plays a live script headless and returns the exit code;
/// any other options go to [`run_cli`].
pub fn run_cli_with_sim(
    args: &[String],
    make_host: impl FnOnce() -> Res<Host>,
    make_engine: impl FnOnce() -> Res<Box<dyn Machine>>,
    adapters: impl FnOnce() -> BTreeMap<String, Adapter>,
    buttons: &[Button],
    sim_buttons: &[Button],
) -> Option<i32> {
    let opt = |k: &str| args.iter().position(|a| a == k).and_then(|i| args.get(i + 1)).cloned();
    let Some(path) = opt("--live-script") else { return run_cli(args, make_engine, adapters, buttons) };
    let run = || -> Result<Vec<String>, String> {
        let text = std::fs::read_to_string(&path).map_err(|e| format!("{path}: {e}"))?;
        let script: Value = serde_json::from_str(&text).map_err(|e| format!("{path}: {e}"))?;
        let mut host = make_host().map_err(|e| e.0)?;
        let res = live_script(&mut host, buttons, sim_buttons, &script);
        for (key, trace) in [("--trace-out", host.trace()), ("--sim-trace-out", host.sim_trace())] {
            if let Some(out) = opt(key) {
                let lines: String = trace.iter().map(|s| format!("{s}\n")).collect();
                std::fs::write(&out, lines).map_err(|e| format!("{out}: {e}"))?;
            }
        }
        let mut p = res.map_err(|e| e.0)?;
        p.extend(host.dropped.iter().map(|d| format!("no simulator or adapter for {d}")));
        Ok(p)
    };
    Some(match run() {
        Ok(p) if p.is_empty() => {
            println!("live script: played");
            0
        }
        Ok(p) => {
            for x in p {
                eprintln!("{x}");
            }
            1
        }
        Err(e) => {
            eprintln!("live script failed: {e}");
            2
        }
    })
}

/// `--live-after SCRIPT.json`: play a live script against the simulator, then return the host so
/// the app opens its window in that state, still live (used for screenshots). None when the
/// option is absent.
pub fn live_after(
    args: &[String],
    make_host: impl FnOnce() -> Res<Host>,
    buttons: &[Button],
    sim_buttons: &[Button],
) -> Option<Res<Host>> {
    let path = args.iter().position(|a| a == "--live-after").and_then(|i| args.get(i + 1))?;
    Some((|| {
        let text = std::fs::read_to_string(path).map_err(|e| Error(format!("{path}: {e}")))?;
        let script: Value = serde_json::from_str(&text).map_err(|e| Error(format!("{path}: {e}")))?;
        let mut host = make_host()?;
        let problems = live_script(&mut host, buttons, sim_buttons, &script)?;
        if !problems.is_empty() {
            return Err(Error(problems.join("; ")));
        }
        Ok(host)
    })())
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
