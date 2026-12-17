//! The step engine: the same step rule as rcm/runtime.py and rcm/hosts/cpp/engine.cpp.
//!
//! Run to completion, inner-first selection, guards on the pre-step state, exit deepest-first,
//! enter outermost-first, eventless transitions until stable, timers owned by states (a
//! generation counter makes a stale timer harmless), region write conflicts are errors,
//! invariants checked after every step.
//!
//! Components nest (Nest): a state may hold a child component, created with fresh data when the
//! state is entered and stopped (its exit actions run) when the state is exited. The parent
//! passes props down (a payload function, recomputed after each parent macrostep), the child
//! sends `output` events up (the parent sees "<State>.<output>"), the parent can `tell` the
//! child an event. Every component has its own queue of internal events; the drain loop runs the
//! first non-empty queue in tree order, exactly as `Runtime._drain` does.
//!
//! Each component has its own record type `D`; `M` is the generated enum of all payload
//! messages of the app, shared by every component. Values cross the trace and the view-model in
//! protobuf JSON form (serde_json). Components of different record types live in one tree as
//! `Box<dyn Node<M>>`.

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

/// The inputs of a function: the record `d`, the event payload `ev`, the props from the parent,
/// and `state(name)`, which says whether a state of this component is active.
pub struct In<'a, D, M> {
    pub d: &'a D,
    pub ev: Option<&'a M>,
    pub props: Option<&'a M>,
    /// Replicate: the list item a props function is computed for.
    pub item: Option<&'a M>,
    /// The key of the replicated child an event came from, or "".
    pub key: &'a str,
    states: &'a [State<D, M>],
    active: &'a BTreeSet<usize>,
}

impl<D, M> In<'_, D, M> {
    /// CEL `state.Name`: Err for a name that is not a state (CEL: no such key).
    pub fn state(&self, name: &str) -> Result<bool, String> {
        self.states
            .iter()
            .position(|s| s.name == name)
            .map(|i| self.active.contains(&i))
            .ok_or_else(|| format!("no such key: {name}"))
    }
}

/// A function body: (inputs) -> T. Err is a CEL run-time error (e.g. index out of range).
pub type Fun<D, M, T> = fn(&In<D, M>) -> Result<T, String>;
pub type GuardFn<D, M> = Fun<D, M, bool>;
/// An action returns the new record.
pub type ActionFn<D, M> = Fun<D, M, D>;
/// A payload function returns a message (for emit, raise, output, tell, or a child's props).
pub type PayloadFn<D, M> = Fun<D, M, M>;
/// A `key` function: the key of one replicated child, as text.
pub type KeyFn<D, M> = Fun<D, M, String>;
/// Replicate: the items of the list in the record, each as its key and its message.
pub type ItemsFn<D, M> = fn(&D) -> Vec<(String, M)>;
/// Parse a payload for an event, `Port.cmd` or `output:<name>` into its message type.
/// Ok(None): the name has no type.
pub type ParseFn<M> = fn(&str, &Value) -> Result<Option<M>, String>;

pub enum Cond<D, M> {
    True,
    Fn(GuardFn<D, M>),
    In(usize),
    /// `{in: Child/State}`: the state (index) holding a child, and a path inside the child.
    InChild(usize, &'static str),
    All(Vec<Cond<D, M>>),
    Any(Vec<Cond<D, M>>),
    Not(Box<Cond<D, M>>),
    Implies(Box<Cond<D, M>>, Box<Cond<D, M>>),
}

/// The payload of an action: none ({}), a JSON literal, or a payload function.
pub enum With<D, M> {
    Default,
    Literal(Value),
    Fn(PayloadFn<D, M>),
}

pub enum Action<D, M> {
    Fn(ActionFn<D, M>),
    Emit { port: &'static str, cmd: &'static str, with: With<D, M> },
    Raise { event: &'static str, with: With<D, M> },
    /// An output event to the parent (the parent sees "<State>.<name>"); at the top: the trace.
    Output { name: &'static str, with: With<D, M> },
    /// An event for the child component in state `state`; for a replicating state, the one
    /// whose key `key` gives, or every one in list order.
    Tell { state: usize, event: &'static str, with: With<D, M>, key: Option<KeyFn<D, M>> },
    /// Forget the history of `state` and of every state inside it (Harel's clh).
    Clear { state: usize },
}

/// A child component held by a state.
pub struct Nest<D, M> {
    pub component: &'static str,
    pub make: fn() -> Res<Box<dyn Node<M>>>,
    pub props: Option<PayloadFn<D, M>>,
    /// Replicate: one child per item of a list in the record, keyed, in list order.
    pub replicate: Option<Replicate<D, M>>,
}

/// One child per item: `items` lists (key, item); props from `props` (with `In::item`), else
/// the item itself.
pub struct Replicate<D, M> {
    pub items: ItemsFn<D, M>,
    pub props: Option<PayloadFn<D, M>>,
}

pub struct Branch<D, M> {
    pub cond: Cond<D, M>,
    pub actions: Vec<Action<D, M>>,
    pub target: Option<usize>, // None: internal (targetless)
    pub ms: i64,               // for `after` branches
    pub history: bool,         // enter the target through its history (`history: true`)
}

/// What a state remembers when it is left: nothing, its active child, or its active atomic states.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum History {
    None,
    Shallow,
    Deep,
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
    pub nest: Option<Nest<D, M>>,
    pub history: History,
    /// View-model /derived/<name>: payload functions of (data, state), computed for the view
    /// only. Component-level; set on the root state (index 0), so that the Spec literal of
    /// generated code stays as it was.
    pub derived: Vec<(&'static str, PayloadFn<D, M>)>,
}

impl<D, M> State<D, M> {
    pub fn new(name: &'static str, parent: Option<usize>, depth: usize, order: usize, kind: Kind) -> Self {
        State {
            name, parent, depth, order, kind, initial: None, children: vec![], entry: vec![], exit: vec![],
            after: vec![], always: vec![], on: BTreeMap::new(), nest: None, history: History::None, derived: vec![],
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

/// An event inside the engine. `timer`: (state, index into `after`).
pub struct Event<M> {
    name: String,
    msg: Option<M>,
    timer: Option<(usize, usize)>,
    key: String, // an output of a replicated child: the child's key
}

#[derive(Clone, Copy)]
pub struct Timer {
    due: i64,
    seq: u64,
    comp: u64,
    state: usize,
    index: usize,
    gen: u64,
}

/// What all components of one run share: the clock, the timers, the queues of internal events
/// (one per component, by id), and the trace step being built.
pub struct Shared<M> {
    now: i64,
    seq: u64,
    next_id: u64,
    timers: Vec<Timer>,
    queues: BTreeMap<u64, VecDeque<Event<M>>>,
    trace: Vec<Value>,
    step: Map<String, Value>,
    changed: Map<String, Value>,
}

impl<M> Shared<M> {
    fn push(&mut self, key: &str, v: Value) {
        self.step.get_mut(key).and_then(Value::as_array_mut).expect("step has the list").push(v);
    }

    fn enqueue(&mut self, comp: u64, ev: Event<M>) {
        self.queues.entry(comp).or_default().push_back(ev);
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
}

/// A running component of any record type, as the tree and the engine see it.
/// Implemented by [`Comp`]; generated code only names it as the result of a child factory.
pub trait Node<M> {
    #[doc(hidden)]
    fn init(&mut self, id: u64, parent: Option<u64>, at: &'static str, path: String, props: Option<M>);
    #[doc(hidden)]
    fn start(&mut self, sh: &mut Shared<M>) -> Res<()>;
    #[doc(hidden)]
    fn stop(&mut self, sh: &mut Shared<M>) -> Res<()>;
    #[doc(hidden)]
    fn id(&self) -> u64;
    /// "" for the top component, "Workout", "Board[3]", ...
    fn path(&self) -> &str;
    #[doc(hidden)]
    fn set_props(&mut self, props: Option<M>);
    /// Replicate: the key of this child.
    #[doc(hidden)]
    fn set_rep(&mut self, key: String);
    #[doc(hidden)]
    fn rep_key(&self) -> Option<&str>;
    /// Its name in paths: the parent's state, with the key for a replicated child ("Board[3]").
    #[doc(hidden)]
    fn label(&self) -> String;
    #[doc(hidden)]
    fn parse_payload(&self, name: &str, payload: &Value) -> Res<Option<M>>;
    #[doc(hidden)]
    fn deliver(&mut self, name: &str, payload: &Value, sh: &mut Shared<M>, hit: &mut Vec<String>) -> Res<()>;
    /// Some(hit) when the component at `target` exists, None otherwise.
    #[doc(hidden)]
    fn send_to(&mut self, target: &str, name: &str, payload: &Value, sh: &mut Shared<M>) -> Res<Option<bool>>;
    #[doc(hidden)]
    fn drain_one(&mut self, sh: &mut Shared<M>) -> Res<bool>;
    /// Some(fired) when the timer's component exists, None otherwise.
    #[doc(hidden)]
    fn fire_timer(&mut self, t: &Timer, sh: &mut Shared<M>) -> Res<Option<bool>>;
    fn is_in_path(&self, path: &str) -> bool;
    fn config(&self, out: &mut Map<String, Value>);
    /// The history store of every component whose spec uses history (trace field "history").
    fn history(&self, out: &mut Map<String, Value>);
    fn view_model(&self) -> Value;
    fn data_at(&self, path: &str) -> Option<Value>;
}

type Chosen<'a, D, M> = Vec<(usize, &'a Branch<D, M>)>;

/// One running component: its record, active states, timers' generations and children.
pub struct Comp<D, M> {
    spec: Rc<Spec<D, M>>,
    id: u64,
    parent: Option<u64>,
    at: &'static str,
    path: String,
    data: D,
    props: Option<M>,
    active: BTreeSet<usize>,
    gen: BTreeMap<usize, u64>,
    children: Vec<(usize, Box<dyn Node<M>>)>, // in the order they were created
    hist: BTreeMap<usize, Vec<usize>>,         // state with history -> what was active in it when left
    rep: Option<String>,                       // Replicate: this child's key
}

fn err<T>(s: impl Into<String>) -> Res<T> {
    Err(Error(s.into()))
}

pub fn to_value<T: Serialize>(v: &T) -> Value {
    serde_json::to_value(v).expect("record serialises")
}

/// A child factory's body: a fresh, not yet started component of this spec.
pub fn boxed<D, M>(spec: Spec<D, M>) -> Res<Box<dyn Node<M>>>
where
    D: Clone + Serialize + DeserializeOwned + 'static,
    M: 'static,
{
    Ok(Box::new(Comp::new(Rc::new(spec))?))
}

/// The payload of an action before it is given its type: a message, or a JSON value.
enum Pay<M> {
    Msg(M),
    Json(Value),
}

impl<D: Clone + Serialize + DeserializeOwned + 'static, M: 'static> Comp<D, M> {
    fn new(spec: Rc<Spec<D, M>>) -> Res<Self> {
        let data: D = serde_json::from_value(spec.data_init.clone())
            .map_err(|e| Error(format!("{}: initial data does not fit the record: {e}", spec.component)))?;
        Ok(Comp {
            spec, id: 0, parent: None, at: "", path: String::new(), data, props: None, active: BTreeSet::new(),
            gen: BTreeMap::new(), children: vec![], hist: BTreeMap::new(), rep: None,
        })
    }

    fn cx<'a>(&'a self, ev: Option<&'a Event<M>>) -> In<'a, D, M> {
        In {
            d: &self.data,
            ev: ev.and_then(|e| e.msg.as_ref()),
            props: self.props.as_ref(),
            item: None,
            key: ev.map(|e| e.key.as_str()).unwrap_or(""),
            states: &self.spec.states,
            active: &self.active,
        }
    }

    fn parse(&self, name: &str, payload: &Value) -> Res<Option<M>> {
        let empty = json!({});
        let p = if payload.is_null() { &empty } else { payload };
        (self.spec.parse)(name, p).map_err(|e| Error(format!("payload of {name} does not fit its type: {e}")))
    }

    fn child(&self, state: usize) -> Option<&dyn Node<M>> {
        self.children.iter().find(|c| c.0 == state).map(|c| &*c.1)
    }

    fn cond(&self, c: &Cond<D, M>, ev: Option<&Event<M>>) -> Res<bool> {
        Ok(match c {
            Cond::True => true,
            Cond::Fn(f) => f(&self.cx(ev)).map_err(Error)?,
            Cond::In(s) => self.active.contains(s),
            Cond::InChild(s, rest) => self.child(*s).map(|ch| ch.is_in_path(rest)).unwrap_or(false),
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

    fn pay(&self, w: &With<D, M>, ev: Option<&Event<M>>) -> Res<Pay<M>> {
        Ok(match w {
            With::Default => Pay::Json(json!({})),
            With::Literal(v) => Pay::Json(v.clone()),
            With::Fn(f) => Pay::Msg(f(&self.cx(ev)).map_err(Error)?),
        })
    }

    /// A payload as the message of `name`, parsed with `parse` (this component's or a child's).
    fn typed(&self, p: Pay<M>, name: &str, parse: impl Fn(&str, &Value) -> Res<Option<M>>) -> Res<Option<M>> {
        match p {
            Pay::Msg(m) => Ok(Some(m)),
            Pay::Json(v) => parse(name, &v),
        }
    }

    fn act(&mut self, a: &Action<D, M>, ev: Option<&Event<M>>, writes: &mut BTreeSet<String>, sh: &mut Shared<M>) -> Res<()> {
        match a {
            Action::Fn(f) => {
                let before = to_value(&self.data);
                let out = f(&self.cx(ev)).map_err(Error)?;
                let after = to_value(&out);
                if let (Value::Object(b), Value::Object(a)) = (&before, &after) {
                    for (k, v) in a {
                        if b.get(k) != Some(v) {
                            writes.insert(k.clone());
                            let c = sh.changed.entry(self.path.clone()).or_insert_with(|| json!({}));
                            c.as_object_mut().unwrap().insert(k.clone(), v.clone());
                        }
                    }
                }
                self.data = out;
            }
            Action::Emit { port, cmd, with } => {
                let name = format!("{port}.{cmd}");
                // as in Python: the payload is read as the command's message type
                let v = match self.pay(with, ev)? {
                    Pay::Msg(m) => (self.spec.to_json)(&m),
                    Pay::Json(v) => v,
                };
                let payload = match self.parse(&name, &v)? {
                    Some(m) => (self.spec.to_json)(&m),
                    None => v,
                };
                let from = if self.path.is_empty() { self.spec.component.to_string() } else { self.path.clone() };
                sh.push("commands", json!({"from": from, "port": port, "cmd": cmd, "payload": payload}));
            }
            Action::Raise { event, with } => {
                let p = self.pay(with, ev)?;
                let msg = self.typed(p, event, |n, v| self.parse(n, v))?;
                sh.enqueue(self.id, Event { name: event.to_string(), msg, timer: None, key: String::new() });
            }
            Action::Output { name, with } => {
                let p = self.pay(with, ev)?;
                let msg = self.typed(p, &format!("output:{name}"), |n, v| self.parse(n, v))?;
                match self.parent {
                    Some(parent) => sh.enqueue(
                        parent,
                        Event { name: format!("{}.{name}", self.at), msg, timer: None, key: self.rep.clone().unwrap_or_default() },
                    ),
                    None => {
                        let payload = msg.as_ref().map(|m| (self.spec.to_json)(m)).unwrap_or_else(|| json!({}));
                        sh.push("outputs", json!({"name": name, "payload": payload}));
                    }
                }
            }
            Action::Clear { state } => {
                let st = *state;
                let gone: Vec<usize> = self.hist.keys().copied().filter(|&k| k == st || self.is_desc(k, st)).collect();
                for k in gone {
                    self.hist.remove(&k);
                }
            }
            Action::Tell { state, event, with, key } => {
                let replicating = self.spec.states[*state].nest.as_ref().map(|n| n.replicate.is_some()).unwrap_or(false);
                let want = match key {
                    Some(f) => Some(f(&self.cx(ev)).map_err(Error)?),
                    None => None,
                };
                for (s, ch) in &self.children {
                    let to_it = *s == *state
                        && (!replicating || want.as_deref().map(|k| ch.rep_key() == Some(k)).unwrap_or(true));
                    if to_it {
                        let p = self.pay(with, ev)?;
                        let msg = self.typed(p, event, |n, v| ch.parse_payload(n, v))?;
                        sh.enqueue(ch.id(), Event { name: event.to_string(), msg, timer: None, key: String::new() });
                        if !replicating {
                            break;
                        }
                    }
                }
            }
        }
        Ok(())
    }

    fn enter(&mut self, s: usize, ev: Option<&Event<M>>, sh: &mut Shared<M>) -> Res<()> {
        let spec = self.spec.clone();
        self.active.insert(s);
        *self.gen.entry(s).or_insert(0) += 1;
        let mut w = BTreeSet::new();
        for a in &spec.states[s].entry {
            self.act(a, ev, &mut w, sh)?;
        }
        let gen = self.gen[&s];
        for (i, b) in spec.states[s].after.iter().enumerate() {
            sh.seq += 1;
            sh.timers.push(Timer { due: sh.now + b.ms, seq: sh.seq, comp: self.id, state: s, index: i, gen });
        }
        if spec.states[s].nest.as_ref().map(|n| n.replicate.is_some()).unwrap_or(false) {
            self.reconcile(s, sh)?;
        } else if let Some(n) = &spec.states[s].nest {
            let props = match n.props {
                Some(f) => Some(f(&self.cx(ev)).map_err(Error)?),
                None => None,
            };
            let mut ch = (n.make)()?;
            sh.next_id += 1;
            let name = spec.states[s].name;
            let path = if self.path.is_empty() { name.to_string() } else { format!("{}/{name}", self.path) };
            ch.init(sh.next_id, Some(self.id), name, path, props);
            self.children.push((s, ch));
            self.children.last_mut().unwrap().1.start(sh)?;
        }
        Ok(())
    }

    /// Replicate: one child per item of the list, keyed by the item's key field, in list order.
    /// A new key starts a child, a key that is gone stops one, the others get new props.
    fn reconcile(&mut self, s: usize, sh: &mut Shared<M>) -> Res<()> {
        let spec = self.spec.clone();
        let n = spec.states[s].nest.as_ref().expect("a replicating state holds a component");
        let r = n.replicate.as_ref().expect("replicate");
        let want = (r.items)(&self.data);
        let mut seen = BTreeSet::new();
        for (k, _) in &want {
            if !seen.insert(k.clone()) {
                return err(format!("{}.{}: two items with key '{k}'", spec.component, spec.states[s].name));
            }
        }
        let mut mine: BTreeMap<String, Box<dyn Node<M>>> = BTreeMap::new();
        let mut gone = vec![];
        let mut others = vec![];
        for (cs, ch) in std::mem::take(&mut self.children) {
            match ch.rep_key().map(|k| k.to_string()) {
                Some(k) if cs == s => {
                    if seen.contains(&k) {
                        mine.insert(k, ch);
                    } else {
                        gone.push(ch);
                    }
                }
                _ => others.push((cs, ch)),
            }
        }
        self.children = others;
        for mut ch in gone {
            ch.stop(sh)?;
        }
        let mut started = vec![];
        for (k, item) in want {
            let props = if let Some(f) = r.props {
                let mut cx = self.cx(None);
                cx.item = Some(&item);
                f(&cx).map_err(Error)?
            } else {
                item
            };
            match mine.remove(&k) {
                Some(mut ch) => {
                    ch.set_props(Some(props));
                    self.children.push((s, ch));
                }
                None => {
                    let mut ch = (n.make)()?;
                    sh.next_id += 1;
                    let label = format!("{}[{k}]", spec.states[s].name);
                    let path = if self.path.is_empty() { label } else { format!("{}/{label}", self.path) };
                    ch.init(sh.next_id, Some(self.id), spec.states[s].name, path, Some(props));
                    ch.set_rep(k);
                    self.children.push((s, ch));
                    started.push(self.children.len() - 1);
                }
            }
        }
        for i in started {
            self.children[i].1.start(sh)?;
        }
        Ok(())
    }

    fn exit_state(&mut self, s: usize, ev: Option<&Event<M>>, sh: &mut Shared<M>) -> Res<()> {
        let spec = self.spec.clone();
        while let Some(i) = self.children.iter().position(|c| c.0 == s) {
            let (_, mut ch) = self.children.remove(i);
            ch.stop(sh)?;
        }
        let mut w = BTreeSet::new();
        for a in &spec.states[s].exit {
            self.act(a, ev, &mut w, sh)?;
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

    /// Before leaving: each state with history remembers its active child (shallow) or its
    /// active atomic states (deep), in document order.
    fn record_history(&mut self, exits: &BTreeSet<usize>) {
        for &s in exits {
            let kind = self.spec.states[s].history;
            if kind == History::None {
                continue;
            }
            let mut keep: Vec<usize> = self
                .active
                .iter()
                .copied()
                .filter(|&a| match kind {
                    History::Shallow => self.spec.states[a].parent == Some(s),
                    _ => self.spec.states[a].kind == Kind::Atomic && self.is_desc(a, s),
                })
                .collect();
            keep.sort_by_key(|&a| self.spec.states[a].order);
            self.hist.insert(s, keep);
        }
    }

    /// Enter s so that the remembered states `keep` become active again; defaults elsewhere.
    fn history_set(&self, s: usize, keep: &[usize], out: &mut Vec<usize>) {
        out.push(s);
        let st = &self.spec.states[s];
        let inside = |c: usize| -> Vec<usize> { keep.iter().copied().filter(|&k| self.is_desc(k, c)).collect() };
        match st.kind {
            Kind::Xor => {
                let next = st.children.iter().copied().find(|&c| keep.iter().any(|&k| k == c || self.is_desc(k, c)));
                match next {
                    Some(c) => self.history_set(c, &inside(c), out),
                    None => self.history_set(st.initial.expect("xor state has an initial child"), &[], out),
                }
            }
            Kind::And => {
                for &c in &st.children {
                    self.history_set(c, &inside(c), out)
                }
            }
            Kind::Atomic => {}
        }
    }

    fn history_json(&self) -> Value {
        let mut o = Map::new();
        for (&s, keep) in &self.hist {
            o.insert(self.spec.states[s].name.into(), json!(keep.iter().map(|&k| self.spec.states[k].name).collect::<Vec<_>>()));
        }
        Value::Object(o)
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

    fn execute(&mut self, chosen: &Chosen<'_, D, M>, ev: Option<&Event<M>>, sh: &mut Shared<M>) -> Res<()> {
        let mut exits = BTreeSet::new();
        for (s, b) in chosen {
            exits.extend(self.exit_set(*s, b));
        }
        self.record_history(&exits);
        let mut ex: Vec<usize> = exits.into_iter().collect();
        ex.sort_by_key(|&s| {
            let st = &self.spec.states[s];
            (std::cmp::Reverse(st.depth), std::cmp::Reverse(st.order))
        });
        for s in ex {
            self.exit_state(s, ev, sh)?;
        }
        let mut all = BTreeSet::new();
        for (s, b) in chosen {
            let mut w = BTreeSet::new();
            for a in &b.actions {
                self.act(a, ev, &mut w, sh)?;
            }
            let clash: Vec<&String> = w.intersection(&all).collect();
            if !clash.is_empty() {
                return err(format!("{}: two transitions in one step wrote {:?}", self.spec.component, clash));
            }
            all.extend(w);
            let tgt = b.target.map(|t| self.spec.states[t].name).unwrap_or("(internal)");
            let prefix = if self.path.is_empty() { String::new() } else { format!("{}: ", self.path) };
            sh.push("fired", Value::String(format!("{prefix}{} -> {tgt}", self.spec.states[*s].name)));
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
                if self.spec.states[0].kind == Kind::And {
                    // every region was left: the others start again
                    for &c in &self.spec.states[0].children {
                        if !path.contains(&c) {
                            self.default_set(c, &mut enter);
                        }
                    }
                }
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
            match self.hist.get(&tgt) {
                Some(keep) if b.history => self.history_set(tgt, &keep.clone(), &mut enter),
                _ => self.default_set(tgt, &mut enter),
            }
        }
        enter.sort_by_key(|&s| (self.spec.states[s].depth, self.spec.states[s].order));
        let mut done = BTreeSet::new();
        for s in enter {
            if !self.active.contains(&s) && done.insert(s) {
                self.enter(s, ev, sh)?;
            }
        }
        Ok(())
    }

    fn settle(&mut self, sh: &mut Shared<M>) -> Res<()> {
        let spec = self.spec.clone();
        for _ in 0..100 {
            let ch = self.select(&spec, None)?;
            if ch.is_empty() {
                return Ok(());
            }
            self.execute(&ch, None, sh)?;
        }
        err(format!("{}: eventless transitions do not settle", self.spec.component))
    }

    /// One event: select, execute, settle; then the children's props are computed again.
    fn macrostep(&mut self, ev: &Event<M>, sh: &mut Shared<M>) -> Res<()> {
        let spec = self.spec.clone();
        let ch = self.select(&spec, Some(ev))?;
        if !ch.is_empty() {
            self.execute(&ch, Some(ev), sh)?;
        }
        self.settle(sh)?;
        for i in 0..self.children.len() {
            let s = self.children[i].0;
            if self.children[i].1.rep_key().is_some() {
                continue;
            }
            if let Some(f) = spec.states[s].nest.as_ref().and_then(|n| n.props) {
                let p = f(&self.cx(None)).map_err(Error)?;
                self.children[i].1.set_props(Some(p));
            }
        }
        for s in 0..spec.states.len() {
            if self.active.contains(&s) && spec.states[s].nest.as_ref().map(|n| n.replicate.is_some()).unwrap_or(false) {
                self.reconcile(s, sh)?;
            }
        }
        Ok(())
    }

    fn accepts(&self, name: &str) -> bool {
        self.spec.accepted.contains(name)
    }

    fn view_model_of(&self) -> Value {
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
                    let ev = Event { name: e.to_string(), msg, timer: None, key: String::new() };
                    self.select(&spec, Some(&ev)).map(|c| !c.is_empty()).unwrap_or(true)
                }
                Err(_) => true,
            };
            enabled.insert(e.to_string(), Value::Bool(on));
        }
        let mut children = Map::new();
        for (s, ch) in &self.children {
            let name = spec.states[*s].name.to_string();
            match ch.rep_key() {
                // a replicating state: [{key, path, vm}] in list order
                Some(k) => {
                    let item = json!({"key": k, "path": ch.path(), "vm": ch.view_model()});
                    children.entry(name).or_insert_with(|| json!([])).as_array_mut().expect("a list").push(item);
                }
                None => {
                    children.insert(name, ch.view_model());
                }
            }
        }
        for &s in &self.active {
            if spec.states[s].nest.as_ref().map(|n| n.replicate.is_some()).unwrap_or(false) {
                children.entry(spec.states[s].name.to_string()).or_insert_with(|| json!([]));
            }
        }
        let props = self.props.as_ref().map(|p| (spec.to_json)(p)).unwrap_or_else(|| json!({}));
        let mut vm = json!({"data": to_value(&self.data), "props": props, "state": state, "enabled": enabled, "children": children});
        if let Some(root) = spec.states.first().filter(|r| !r.derived.is_empty()) {
            let mut derived = Map::new();
            for (name, f) in &root.derived {
                // an error in a view-only function shows as null rather than stopping the app
                let v = f(&self.cx(None)).map(|m| (spec.to_json)(&m)).unwrap_or(Value::Null);
                derived.insert(name.to_string(), v);
            }
            vm["derived"] = Value::Object(derived);
        }
        vm
    }

    fn invariants(&self) -> Res<Vec<Value>> {
        let mut bad = vec![];
        for (name, c) in &self.spec.invariants {
            if !self.cond(c, None)? {
                bad.push(json!(name));
            }
        }
        Ok(bad)
    }
}

impl<D: Clone + Serialize + DeserializeOwned + 'static, M: 'static> Node<M> for Comp<D, M> {
    fn init(&mut self, id: u64, parent: Option<u64>, at: &'static str, path: String, props: Option<M>) {
        self.id = id;
        self.parent = parent;
        self.at = at;
        self.path = path;
        self.props = props;
    }

    fn start(&mut self, sh: &mut Shared<M>) -> Res<()> {
        let mut nodes = vec![];
        self.default_set(0, &mut nodes);
        for s in nodes {
            self.enter(s, None, sh)?;
        }
        self.settle(sh)
    }

    /// Children first, then the exit actions of every active state, deepest first. The
    /// component's queue goes with it, and its timers can no longer find it.
    fn stop(&mut self, sh: &mut Shared<M>) -> Res<()> {
        for (_, mut ch) in std::mem::take(&mut self.children) {
            ch.stop(sh)?;
        }
        let spec = self.spec.clone();
        let mut act: Vec<usize> = self.active.iter().copied().collect();
        act.sort_by_key(|&s| (std::cmp::Reverse(spec.states[s].depth), std::cmp::Reverse(spec.states[s].order)));
        for s in act {
            for a in &spec.states[s].exit {
                self.act(a, None, &mut BTreeSet::new(), sh)?;
            }
        }
        self.active.clear();
        sh.queues.remove(&self.id);
        Ok(())
    }

    fn path(&self) -> &str {
        &self.path
    }

    fn id(&self) -> u64 {
        self.id
    }

    fn set_rep(&mut self, key: String) {
        self.rep = Some(key);
    }

    fn rep_key(&self) -> Option<&str> {
        self.rep.as_deref()
    }

    fn label(&self) -> String {
        match &self.rep {
            Some(k) => format!("{}[{k}]", self.at),
            None => self.at.to_string(),
        }
    }

    fn set_props(&mut self, props: Option<M>) {
        self.props = props;
    }

    fn parse_payload(&self, name: &str, payload: &Value) -> Res<Option<M>> {
        self.parse(name, payload)
    }

    /// Children first (in creation order), then this component if it accepts the event.
    fn deliver(&mut self, name: &str, payload: &Value, sh: &mut Shared<M>, hit: &mut Vec<String>) -> Res<()> {
        for i in 0..self.children.len() {
            self.children[i].1.deliver(name, payload, sh, hit)?;
        }
        if self.accepts(name) {
            let msg = self.parse(name, payload)?;
            hit.push(self.path.clone());
            self.macrostep(&Event { name: name.to_string(), msg, timer: None, key: String::new() }, sh)?;
        }
        Ok(())
    }

    fn send_to(&mut self, target: &str, name: &str, payload: &Value, sh: &mut Shared<M>) -> Res<Option<bool>> {
        if self.path == target {
            if !self.accepts(name) {
                return Ok(Some(false));
            }
            let msg = self.parse(name, payload)?;
            self.macrostep(&Event { name: name.to_string(), msg, timer: None, key: String::new() }, sh)?;
            return Ok(Some(true));
        }
        for i in 0..self.children.len() {
            if let Some(r) = self.children[i].1.send_to(target, name, payload, sh)? {
                return Ok(Some(r));
            }
        }
        Ok(None)
    }

    fn drain_one(&mut self, sh: &mut Shared<M>) -> Res<bool> {
        if let Some(ev) = sh.queues.get_mut(&self.id).and_then(VecDeque::pop_front) {
            self.macrostep(&ev, sh)?;
            return Ok(true);
        }
        for i in 0..self.children.len() {
            if self.children[i].1.drain_one(sh)? {
                return Ok(true);
            }
        }
        Ok(false)
    }

    fn fire_timer(&mut self, t: &Timer, sh: &mut Shared<M>) -> Res<Option<bool>> {
        if t.comp == self.id {
            if !(self.active.contains(&t.state) && self.gen.get(&t.state) == Some(&t.gen)) {
                return Ok(Some(false));
            }
            let name = self.spec.states[t.state].name;
            sh.begin(&format!("after {name}"), &json!({}), "timer");
            let ev = Event { name: format!("after:{name}"), msg: None, timer: Some((t.state, t.index)), key: String::new() };
            self.macrostep(&ev, sh)?;
            return Ok(Some(true));
        }
        for i in 0..self.children.len() {
            if let Some(r) = self.children[i].1.fire_timer(t, sh)? {
                return Ok(Some(r));
            }
        }
        Ok(None)
    }

    fn is_in_path(&self, path: &str) -> bool {
        match path.split_once('/') {
            None => self.active.iter().any(|&s| self.spec.states[s].name == path),
            Some((child, rest)) => self
                .children
                .iter()
                .find(|(_, ch)| ch.label() == child)
                .map(|(_, ch)| ch.is_in_path(rest))
                .unwrap_or(false),
        }
    }

    fn config(&self, out: &mut Map<String, Value>) {
        let cfg: Vec<Value> = self.atomics().iter().map(|&a| json!(self.spec.states[a].name)).collect();
        out.insert(self.path.clone(), Value::Array(cfg));
        for (_, ch) in &self.children {
            ch.config(out);
        }
    }

    fn history(&self, out: &mut Map<String, Value>) {
        if self.spec.states.iter().any(|st| st.history != History::None) {
            out.insert(self.path.clone(), self.history_json());
        }
        for (_, ch) in &self.children {
            ch.history(out);
        }
    }

    fn view_model(&self) -> Value {
        self.view_model_of()
    }

    fn data_at(&self, path: &str) -> Option<Value> {
        if self.path == path {
            return Some(to_value(&self.data));
        }
        self.children.iter().find_map(|(_, ch)| ch.data_at(path))
    }
}

/// A run: the top component (record type `D`) with its tree of children, and the shared clock,
/// timers, queues and trace.
pub struct Engine<D, M> {
    root: Comp<D, M>,
    sh: Shared<M>,
}

impl<D: Clone + Serialize + DeserializeOwned + 'static, M: 'static> Engine<D, M> {
    pub fn new(spec: Spec<D, M>) -> Res<Self> {
        let root = Comp::new(Rc::new(spec))?;
        let sh = Shared {
            now: 0, seq: 0, next_id: 0, timers: vec![], queues: BTreeMap::new(), trace: vec![], step: Map::new(),
            changed: Map::new(),
        };
        let mut e = Engine { root, sh };
        e.sh.begin("start", &json!({}), "init");
        e.root.start(&mut e.sh)?;
        e.drain()?;
        e.end()?;
        Ok(e)
    }

    pub fn trace(&self) -> &[Value] {
        &self.sh.trace
    }

    /// Drops the first `n` steps of the trace (a long live session keeps only its recent steps).
    pub fn forget_trace(&mut self, n: usize) {
        let n = n.min(self.sh.trace.len());
        self.sh.trace.drain(..n);
    }

    /// The record of the top component.
    pub fn data(&self) -> Value {
        to_value(&self.root.data)
    }

    /// The record of the component at `path` ("" is the top, "Workout" a child), if it runs.
    pub fn data_at(&self, path: &str) -> Option<Value> {
        self.root.data_at(path)
    }

    pub fn now(&self) -> i64 {
        self.sh.now
    }

    /// Whether a state of the top component is active.
    pub fn is_in(&self, name: &str) -> bool {
        self.root.is_in_path(name)
    }

    /// The same for a path into children, e.g. "Workout/Set".
    pub fn is_in_path(&self, path: &str) -> bool {
        self.root.is_in_path(path)
    }

    fn drain(&mut self) -> Res<()> {
        for _ in 0..1000 {
            if !self.root.drain_one(&mut self.sh)? {
                return Ok(());
            }
        }
        err("internal events do not settle")
    }

    /// An event from outside: a view intent (source "view") or a port event (source "port:P"),
    /// delivered to every component that accepts it, children first.
    pub fn send(&mut self, name: &str, payload: &Value, source: &str) -> Res<()> {
        self.send_to(None, name, payload, source)
    }

    /// `target`: the path of the component that owns the button ("" is the top, "Workout" a
    /// child); None delivers to every active component that accepts the event.
    pub fn send_to(&mut self, target: Option<&str>, name: &str, payload: &Value, source: &str) -> Res<()> {
        let empty = json!({});
        let payload = if payload.is_null() { &empty } else { payload };
        self.sh.begin(name, payload, source);
        let hit = match target {
            None => {
                let mut hit = vec![];
                self.root.deliver(name, payload, &mut self.sh, &mut hit)?;
                !hit.is_empty()
            }
            Some(t) => self.root.send_to(t, name, payload, &mut self.sh)?.unwrap_or(false),
        };
        if !hit {
            self.sh.step.insert("ignored".into(), Value::Bool(true));
        }
        self.drain()?;
        self.end()
    }

    /// Move the virtual clock forward; every due timer whose state is still active fires.
    pub fn advance(&mut self, ms: i64) -> Res<()> {
        let target = self.sh.now + ms;
        loop {
            let timers = &self.sh.timers;
            let Some(i) = (0..timers.len()).min_by_key(|&i| (timers[i].due, timers[i].seq)) else { break };
            if timers[i].due > target {
                break;
            }
            let t = self.sh.timers.remove(i);
            self.sh.now = t.due;
            if self.root.fire_timer(&t, &mut self.sh)? == Some(true) {
                self.drain()?;
                self.end()?;
            }
        }
        self.sh.now = target;
        Ok(())
    }

    /// True while some timer is waiting (the host keeps its clock running only then).
    pub fn has_timers(&self) -> bool {
        !self.sh.timers.is_empty()
    }

    /// {data, props, state: {State: bool}, enabled: {Event: bool}, children: {State: vm}},
    /// as in rcm/view.py.
    pub fn view_model(&self) -> Value {
        self.root.view_model_of()
    }

    fn end(&mut self) -> Res<()> {
        let mut s = std::mem::take(&mut self.sh.step);
        s.insert("changed".into(), Value::Object(std::mem::take(&mut self.sh.changed)));
        let mut cfg = Map::new();
        self.root.config(&mut cfg);
        s.insert("config".into(), Value::Object(cfg));
        let mut hist = Map::new();
        self.root.history(&mut hist);
        if !hist.is_empty() {
            s.insert("history".into(), Value::Object(hist));
        }
        let bad = self.root.invariants()?;
        if !bad.is_empty() {
            s.insert("violations".into(), Value::Array(bad));
        }
        self.sh.trace.push(Value::Object(s));
        Ok(())
    }
}
