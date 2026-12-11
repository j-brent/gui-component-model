//! The step engine: the same step rule as rcm/runtime.py and rcm/hosts/cpp/engine.cpp.
//!
//! Run to completion, inner-first selection, guards on the pre-step state, exit deepest-first,
//! enter outermost-first, eventless transitions until stable, timers owned by states (a
//! generation counter makes a stale timer harmless), region write conflicts are errors,
//! invariants checked after every step. Single component (no Nest yet).
//!
//! The data record `D` is a plain generated struct; `M` is the generated enum of all payload
//! messages. Values cross the trace and the view-model in protobuf JSON form (serde_json).

use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::rc::Rc;

use serde::{de::DeserializeOwned, Serialize};
use serde_json::{json, Map, Value};

#[derive(Debug, Clone)]
pub struct Error(pub String);

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for Error {}

pub type Res<T> = Result<T, Error>;

/// A guard: (record, payload) -> bool. Err is a CEL run-time error (e.g. index out of range).
pub type GuardFn<D, M> = fn(&D, Option<&M>) -> Result<bool, String>;
/// An action: (record, payload) -> the new record.
pub type ActionFn<D, M> = fn(&D, Option<&M>) -> Result<D, String>;
/// Parse a payload for an event or `Port.cmd` into its message type. Ok(None): the name has no type.
pub type ParseFn<M> = fn(&str, &Value) -> Result<Option<M>, String>;

pub enum Cond<D, M> {
    True,
    Fn(GuardFn<D, M>),
    In(usize),
    All(Vec<Cond<D, M>>),
    Any(Vec<Cond<D, M>>),
    Not(Box<Cond<D, M>>),
    Implies(Box<Cond<D, M>>, Box<Cond<D, M>>),
}

pub enum Action<D, M> {
    Fn(ActionFn<D, M>),
    Emit { port: &'static str, cmd: &'static str, literal: Value },
    Raise(&'static str),
}

pub struct Branch<D, M> {
    pub cond: Cond<D, M>,
    pub actions: Vec<Action<D, M>>,
    pub target: Option<usize>, // None: internal (targetless)
    pub ms: i64,               // for `after` branches
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Kind {
    Atomic,
    Xor,
    And,
}

pub struct State<D, M> {
    pub name: &'static str,
    pub parent: Option<usize>,
    pub depth: usize,
    pub order: usize,
    pub kind: Kind,
    pub initial: Option<usize>,
    pub children: Vec<usize>,
    pub entry: Vec<Action<D, M>>,
    pub exit: Vec<Action<D, M>>,
    pub after: Vec<Branch<D, M>>,
    pub always: Vec<Branch<D, M>>,
    pub on: BTreeMap<&'static str, Vec<Branch<D, M>>>,
}

impl<D, M> State<D, M> {
    pub fn new(name: &'static str, parent: Option<usize>, depth: usize, order: usize, kind: Kind) -> Self {
        State {
            name, parent, depth, order, kind, initial: None, children: vec![], entry: vec![], exit: vec![],
            after: vec![], always: vec![], on: BTreeMap::new(),
        }
    }
}

pub struct Spec<D, M> {
    pub component: &'static str,
    pub states: Vec<State<D, M>>, // index 0 is the root
    pub data_init: Value,
    pub parse: ParseFn<M>,
    pub to_json: fn(&M) -> Value,
    pub view_events: Vec<&'static str>, // declared intents, sorted
    pub accepted: BTreeSet<&'static str>, // intents + port events this component accepts
    pub invariants: Vec<(&'static str, Cond<D, M>)>,
}

struct Event<M> {
    name: String,
    msg: Option<M>,
    timer: Option<(usize, usize)>, // (state, index into `after`)
}

#[derive(Clone, Copy)]
struct Timer {
    due: i64,
    seq: u64,
    state: usize,
    index: usize,
    gen: u64,
}

type Chosen<'a, D, M> = Vec<(usize, &'a Branch<D, M>)>;

pub struct Engine<D, M> {
    spec: Rc<Spec<D, M>>,
    data: D,
    active: BTreeSet<usize>,
    gen: BTreeMap<usize, u64>,
    timers: Vec<Timer>,
    now: i64,
    seq: u64,
    queue: VecDeque<Event<M>>,
    trace: Vec<Value>,
    step: Map<String, Value>,
    changed: Map<String, Value>,
}

fn err<T>(s: impl Into<String>) -> Res<T> {
    Err(Error(s.into()))
}

pub fn to_value<T: Serialize>(v: &T) -> Value {
    serde_json::to_value(v).expect("record serialises")
}

impl<D: Clone + Serialize + DeserializeOwned, M> Engine<D, M> {
    pub fn new(spec: Spec<D, M>) -> Res<Self> {
        let data: D = serde_json::from_value(spec.data_init.clone())
            .map_err(|e| Error(format!("initial data does not fit the record: {e}")))?;
        let mut e = Engine {
            spec: Rc::new(spec), data, active: BTreeSet::new(), gen: BTreeMap::new(), timers: vec![], now: 0,
            seq: 0, queue: VecDeque::new(), trace: vec![], step: Map::new(), changed: Map::new(),
        };
        e.begin("start", &json!({}), "init");
        let mut nodes = vec![];
        e.default_set(0, &mut nodes);
        for s in nodes {
            e.enter(s, None)?;
        }
        e.settle()?;
        e.drain()?;
        e.end()?;
        Ok(e)
    }

    pub fn trace(&self) -> &[Value] {
        &self.trace
    }

    pub fn data(&self) -> Value {
        to_value(&self.data)
    }

    pub fn now(&self) -> i64 {
        self.now
    }

    pub fn is_in(&self, name: &str) -> bool {
        self.active.iter().any(|&s| self.spec.states[s].name == name)
    }

    fn parse(&self, name: &str, payload: &Value) -> Res<Option<M>> {
        let empty = json!({});
        let p = if payload.is_null() { &empty } else { payload };
        (self.spec.parse)(name, p).map_err(|e| Error(format!("payload of {name} does not fit its type: {e}")))
    }

    fn cond(&self, c: &Cond<D, M>, ev: Option<&Event<M>>) -> Res<bool> {
        Ok(match c {
            Cond::True => true,
            Cond::Fn(f) => f(&self.data, ev.and_then(|e| e.msg.as_ref())).map_err(Error)?,
            Cond::In(s) => self.active.contains(s),
            Cond::All(k) => {
                for x in k {
                    if !self.cond(x, ev)? {
                        return Ok(false);
                    }
                }
                true
            }
            Cond::Any(k) => {
                for x in k {
                    if self.cond(x, ev)? {
                        return Ok(true);
                    }
                }
                false
            }
            Cond::Not(x) => !self.cond(x, ev)?,
            Cond::Implies(a, b) => !self.cond(a, ev)? || self.cond(b, ev)?,
        })
    }

    fn act(&mut self, a: &Action<D, M>, ev: Option<&Event<M>>, writes: &mut BTreeSet<String>) -> Res<()> {
        match a {
            Action::Fn(f) => {
                let before = to_value(&self.data);
                let out = f(&self.data, ev.and_then(|e| e.msg.as_ref())).map_err(Error)?;
                let after = to_value(&out);
                if let (Value::Object(b), Value::Object(a)) = (&before, &after) {
                    for (k, v) in a {
                        if b.get(k) != Some(v) {
                            writes.insert(k.clone());
                            let c = self.changed.entry("").or_insert_with(|| json!({}));
                            c.as_object_mut().unwrap().insert(k.clone(), v.clone());
                        }
                    }
                }
                self.data = out;
            }
            Action::Emit { port, cmd, literal } => {
                let name = format!("{port}.{cmd}");
                let payload = match self.parse(&name, literal)? {
                    Some(m) => (self.spec.to_json)(&m),
                    None => literal.clone(),
                };
                let c = json!({"from": self.spec.component, "port": port, "cmd": cmd, "payload": payload});
                self.step.get_mut("commands").unwrap().as_array_mut().unwrap().push(c);
            }
            Action::Raise(event) => {
                let msg = self.parse(event, &json!({}))?;
                self.queue.push_back(Event { name: event.to_string(), msg, timer: None });
            }
        }
        Ok(())
    }

    fn enter(&mut self, s: usize, ev: Option<&Event<M>>) -> Res<()> {
        let spec = self.spec.clone();
        self.active.insert(s);
        *self.gen.entry(s).or_insert(0) += 1;
        let mut w = BTreeSet::new();
        for a in &spec.states[s].entry {
            self.act(a, ev, &mut w)?;
        }
        let gen = self.gen[&s];
        for (i, b) in spec.states[s].after.iter().enumerate() {
            self.seq += 1;
            self.timers.push(Timer { due: self.now + b.ms, seq: self.seq, state: s, index: i, gen });
        }
        Ok(())
    }

    fn exit_state(&mut self, s: usize, ev: Option<&Event<M>>) -> Res<()> {
        let spec = self.spec.clone();
        let mut w = BTreeSet::new();
        for a in &spec.states[s].exit {
            self.act(a, ev, &mut w)?;
        }
        self.active.remove(&s);
        *self.gen.entry(s).or_insert(0) += 1; // invalidates its timers
        Ok(())
    }

    fn default_set(&self, s: usize, out: &mut Vec<usize>) {
        out.push(s);
        let st = &self.spec.states[s];
        match st.kind {
            Kind::Xor => self.default_set(st.initial.expect("xor state has an initial child"), out),
            Kind::And => {
                for &c in &st.children {
                    self.default_set(c, out)
                }
            }
            Kind::Atomic => {}
        }
    }

    fn ancestors(&self, s: usize) -> impl Iterator<Item = usize> + '_ {
        std::iter::successors(self.spec.states[s].parent, move |&p| self.spec.states[p].parent)
    }

    fn is_desc(&self, s: usize, anc: usize) -> bool {
        self.ancestors(s).any(|p| p == anc)
    }

    fn domain(&self, src: usize, tgt: usize) -> Option<usize> {
        self.ancestors(src).find(|&a| self.spec.states[a].kind == Kind::Xor && self.is_desc(tgt, a))
    }

    fn exit_set(&self, src: usize, b: &Branch<D, M>) -> BTreeSet<usize> {
        let Some(tgt) = b.target else { return BTreeSet::new() };
        let dom = self.domain(src, tgt);
        self.active
            .iter()
            .copied()
            .filter(|&s| match dom {
                None => s != 0,
                Some(d) => self.is_desc(s, d),
            })
            .collect()
    }

    fn atomics(&self) -> Vec<usize> {
        let mut a: Vec<usize> =
            self.active.iter().copied().filter(|&s| self.spec.states[s].kind == Kind::Atomic).collect();
        a.sort_by_key(|&s| self.spec.states[s].order);
        a
    }

    fn select<'a>(&self, spec: &'a Spec<D, M>, ev: Option<&Event<M>>) -> Res<Chosen<'a, D, M>> {
        let mut chosen: Chosen<'a, D, M> = vec![];
        let mut exits = BTreeSet::new();
        for a in self.atomics() {
            for s in std::iter::once(a).chain(self.ancestors(a)) {
                let st = &spec.states[s];
                let bs: Vec<&'a Branch<D, M>> = match ev {
                    None => st.always.iter().collect(),
                    Some(Event { timer: Some((ts, ti)), .. }) => {
                        if s == *ts { vec![&st.after[*ti]] } else { vec![] }
                    }
                    Some(e) => st.on.get(e.name.as_str()).map(|v| v.iter().collect()).unwrap_or_default(),
                };
                let mut hit = None;
                for b in bs {
                    if self.cond(&b.cond, ev)? {
                        hit = Some(b);
                        break;
                    }
                }
                if let Some(h) = hit {
                    if !chosen.iter().any(|(_, c)| std::ptr::eq(*c, h)) {
                        let ex = self.exit_set(s, h);
                        if ex.is_disjoint(&exits) {
                            chosen.push((s, h));
                            exits.extend(ex);
                        }
                    }
                    break;
                }
            }
        }
        Ok(chosen)
    }

    fn execute(&mut self, chosen: &Chosen<'_, D, M>, ev: Option<&Event<M>>) -> Res<()> {
        let mut exits = BTreeSet::new();
        for (s, b) in chosen {
            exits.extend(self.exit_set(*s, b));
        }
        let mut ex: Vec<usize> = exits.into_iter().collect();
        ex.sort_by_key(|&s| {
            let st = &self.spec.states[s];
            (std::cmp::Reverse(st.depth), std::cmp::Reverse(st.order))
        });
        for s in ex {
            self.exit_state(s, ev)?;
        }
        let mut all = BTreeSet::new();
        for (s, b) in chosen {
            let mut w = BTreeSet::new();
            for a in &b.actions {
                self.act(a, ev, &mut w)?;
            }
            let clash: Vec<&String> = w.intersection(&all).collect();
            if !clash.is_empty() {
                return err(format!("{}: two transitions in one step wrote {:?}", self.spec.component, clash));
            }
            all.extend(w);
            let tgt = b.target.map(|t| self.spec.states[t].name).unwrap_or("(internal)");
            let f = format!("{} -> {}", self.spec.states[*s].name, tgt);
            self.step.get_mut("fired").unwrap().as_array_mut().unwrap().push(Value::String(f));
        }
        let mut enter = vec![];
        for (s, b) in chosen {
            let Some(tgt) = b.target else { continue };
            let dom = self.domain(*s, tgt);
            let mut path = vec![tgt];
            for a in self.ancestors(tgt) {
                if Some(a) == dom {
                    break;
                }
                path.insert(0, a);
            }
            if dom.is_none() {
                path.retain(|&n| n != 0);
            }
            for &n in &path[..path.len() - 1] {
                enter.push(n);
                if self.spec.states[n].kind == Kind::And {
                    for &c in &self.spec.states[n].children {
                        if !path.contains(&c) {
                            self.default_set(c, &mut enter);
                        }
                    }
                }
            }
            self.default_set(tgt, &mut enter);
        }
        enter.sort_by_key(|&s| (self.spec.states[s].depth, self.spec.states[s].order));
        let mut done = BTreeSet::new();
        for s in enter {
            if !self.active.contains(&s) && done.insert(s) {
                self.enter(s, ev)?;
            }
        }
        Ok(())
    }

    fn settle(&mut self) -> Res<()> {
        let spec = self.spec.clone();
        for _ in 0..100 {
            let ch = self.select(&spec, None)?;
            if ch.is_empty() {
                return Ok(());
            }
            self.execute(&ch, None)?;
        }
        err(format!("{}: eventless transitions do not settle", self.spec.component))
    }

    fn macrostep(&mut self, ev: &Event<M>) -> Res<()> {
        let spec = self.spec.clone();
        let ch = self.select(&spec, Some(ev))?;
        if !ch.is_empty() {
            self.execute(&ch, Some(ev))?;
        }
        self.settle()
    }

    fn drain(&mut self) -> Res<()> {
        for _ in 0..1000 {
            let Some(e) = self.queue.pop_front() else { return Ok(()) };
            self.macrostep(&e)?;
        }
        err("internal events do not settle")
    }

    /// An event from outside: a view intent (source "view") or a port event (source "port:P").
    pub fn send(&mut self, name: &str, payload: &Value, source: &str) -> Res<()> {
        let empty = json!({});
        let payload = if payload.is_null() { &empty } else { payload };
        self.begin(name, payload, source);
        if self.spec.accepted.contains(name) {
            let msg = self.parse(name, payload)?;
            self.macrostep(&Event { name: name.to_string(), msg, timer: None })?;
        } else {
            self.step.insert("ignored".into(), Value::Bool(true));
        }
        self.drain()?;
        self.end()
    }

    /// Move the virtual clock forward; every due timer whose state is still active fires.
    pub fn advance(&mut self, ms: i64) -> Res<()> {
        let target = self.now + ms;
        loop {
            let Some(i) = (0..self.timers.len()).min_by_key(|&i| (self.timers[i].due, self.timers[i].seq)) else {
                break;
            };
            if self.timers[i].due > target {
                break;
            }
            let t = self.timers.remove(i);
            self.now = t.due;
            if self.active.contains(&t.state) && self.gen.get(&t.state) == Some(&t.gen) {
                let name = self.spec.states[t.state].name;
                self.begin(&format!("after {name}"), &json!({}), "timer");
                let ev = Event { name: format!("after:{name}"), msg: None, timer: Some((t.state, t.index)) };
                self.macrostep(&ev)?;
                self.drain()?;
                self.end()?;
            }
        }
        self.now = target;
        Ok(())
    }

    /// True while some timer is waiting (the host keeps its clock running only then).
    pub fn has_timers(&self) -> bool {
        !self.timers.is_empty()
    }

    /// {data, props, state: {State: bool}, enabled: {Event: bool}}, as in rcm/view.py.
    pub fn view_model(&self) -> Value {
        let spec = self.spec.clone();
        let mut state = Map::new();
        for (i, s) in spec.states.iter().enumerate() {
            state.insert(s.name.into(), Value::Bool(self.active.contains(&i)));
        }
        let mut enabled = Map::new();
        for e in &spec.view_events {
            // A guard that needs payload fields may fail on the default payload: then leave it
            // to the transition (enabled), exactly as the Python view-model does.
            let on = match self.parse(e, &json!({})) {
                Ok(msg) => {
                    let ev = Event { name: e.to_string(), msg, timer: None };
                    self.select(&spec, Some(&ev)).map(|c| !c.is_empty()).unwrap_or(true)
                }
                Err(_) => true,
            };
            enabled.insert(e.to_string(), Value::Bool(on));
        }
        json!({"data": to_value(&self.data), "props": {}, "state": state, "enabled": enabled})
    }

    fn begin(&mut self, name: &str, payload: &Value, source: &str) {
        let mut m = Map::new();
        m.insert("step".into(), json!(self.trace.len()));
        m.insert("t".into(), json!(self.now));
        m.insert("event".into(), json!(name));
        m.insert("source".into(), json!(source));
        m.insert("payload".into(), payload.clone());
        m.insert("fired".into(), json!([]));
        m.insert("commands".into(), json!([]));
        m.insert("outputs".into(), json!([]));
        self.step = m;
        self.changed = Map::new();
    }

    fn end(&mut self) -> Res<()> {
        let mut s = std::mem::take(&mut self.step);
        s.insert("changed".into(), Value::Object(std::mem::take(&mut self.changed)));
        let cfg: Vec<Value> = self.atomics().iter().map(|&a| json!(self.spec.states[a].name)).collect();
        s.insert("config".into(), json!({"": cfg}));
        let spec = self.spec.clone();
        let mut bad = vec![];
        for (name, c) in &spec.invariants {
            if !self.cond(c, None)? {
                bad.push(json!(name));
            }
        }
        if !bad.is_empty() {
            s.insert("violations".into(), Value::Array(bad));
        }
        self.trace.push(Value::Object(s));
        Ok(())
    }
}
