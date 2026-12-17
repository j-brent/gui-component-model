//! Nest: a child component in a state of its parent, built by hand. The expected trace lines
//! are those of the Python interpreter (rcm/runtime.py) for this spec, written in YAML:
//!
//! ```yaml
//! component: Parent                       # data {limit: 2, got: 0}
//! components: {Child: child.yaml}
//! invariants: {noTimeout: {not: {in: Run/Timeout}}}
//! root:
//!   initial: Idle
//!   on: {SetLimit: {do: raiseLimit}}      # limit += 1
//!   states:
//!     Idle: {on: {Go: {to: Run}}}
//!     Run:
//!       component: Child
//!       props: childProps                 # -> {limit}
//!       on:
//!         Run.done: {do: record, to: Idle}   # got := ev.n
//!         Poke:     {do: {tell: Run, event: Bump}}
//!         Leave:    {to: Idle}
//! ---
//! component: Child                        # data {n: 0}, outputs {done}
//! root:
//!   initial: Counting
//!   states:
//!     Counting:
//!       after:  {ms: 1000, to: Timeout}
//!       exit:   {emit: Dev.release}
//!       on:     {Bump: {do: inc}}            # n += 1
//!       always: {if: full, to: Done}        # n >= props.limit
//!     Timeout: {}
//!     Done: {entry: {output: done, with: donePayload}}   # -> {n}
//! ```

use rcm_engine::engine::{self as e, Action, Branch, Cond, Engine, In, Kind, Nest, Node, Res, Spec, State, With};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
struct PData {
    limit: i32,
    got: i32,
}

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
struct CData {
    n: i32,
}

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
struct Props {
    limit: i32,
}

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
struct Done {
    n: i32,
}

enum Payload {
    Props(Props),
    Done(Done),
}

fn to_json(p: &Payload) -> Value {
    match p {
        Payload::Props(x) => serde_json::to_value(x).unwrap(),
        Payload::Done(x) => serde_json::to_value(x).unwrap(),
    }
}

fn untyped(_: &str, _: &Value) -> Result<Option<Payload>, String> {
    Ok(None)
}

// ---- Parent
fn child_props(cx: &In<PData, Payload>) -> Result<Payload, String> {
    Ok(Payload::Props(Props { limit: cx.d.limit }))
}
fn record(cx: &In<PData, Payload>) -> Result<PData, String> {
    match cx.ev {
        Some(Payload::Done(d)) => Ok(PData { got: d.n, ..cx.d.clone() }),
        _ => Err("record: no Done payload".into()),
    }
}
fn raise_limit(cx: &In<PData, Payload>) -> Result<PData, String> {
    Ok(PData { limit: cx.d.limit + 1, ..cx.d.clone() })
}

// ---- Child
fn inc(cx: &In<CData, Payload>) -> Result<CData, String> {
    Ok(CData { n: cx.d.n + 1 })
}
fn full(cx: &In<CData, Payload>) -> Result<bool, String> {
    match cx.props {
        Some(Payload::Props(p)) => Ok(cx.d.n >= p.limit),
        _ => Err("full: no props".into()),
    }
}
fn done_payload(cx: &In<CData, Payload>) -> Result<Payload, String> {
    Ok(Payload::Done(Done { n: cx.d.n }))
}

fn br<D, M>(cond: Cond<D, M>, actions: Vec<Action<D, M>>, target: Option<usize>, ms: i64) -> Branch<D, M> {
    Branch { cond, actions, target, ms, history: false }
}

fn child() -> Res<Box<dyn Node<Payload>>> {
    let mut root = State::new("Child", None, 0, 0, Kind::Xor);
    root.initial = Some(1);
    root.children = vec![1, 2, 3];
    let mut counting = State::new("Counting", Some(0), 1, 1, Kind::Atomic);
    counting.after = vec![br(Cond::True, vec![], Some(2), 1000)];
    counting.exit = vec![Action::Emit { port: "Dev", cmd: "release", with: With::Default }];
    counting.on.insert("Bump", vec![br(Cond::True, vec![Action::Fn(inc)], None, 0)]);
    counting.always = vec![br(Cond::Fn(full), vec![], Some(3), 0)];
    let timeout = State::new("Timeout", Some(0), 1, 2, Kind::Atomic);
    let mut done = State::new("Done", Some(0), 1, 3, Kind::Atomic);
    done.entry = vec![Action::Output { name: "done", with: With::Fn(done_payload) }];
    e::boxed(Spec {
        component: "Child",
        states: vec![root, counting, timeout, done],
        data_init: json!({"n": 0}),
        parse: untyped,
        to_json,
        view_events: vec!["Bump"],
        accepted: ["Bump"].into_iter().collect(),
        invariants: vec![],
    })
}

fn parent() -> Engine<PData, Payload> {
    let mut root = State::new("Parent", None, 0, 0, Kind::Xor);
    root.initial = Some(1);
    root.children = vec![1, 2];
    root.on.insert("SetLimit", vec![br(Cond::True, vec![Action::Fn(raise_limit)], None, 0)]);
    let mut idle = State::new("Idle", Some(0), 1, 1, Kind::Atomic);
    idle.on.insert("Go", vec![br(Cond::True, vec![], Some(2), 0)]);
    let mut run = State::new("Run", Some(0), 1, 2, Kind::Atomic);
    run.nest = Some(Nest { component: "Child", make: child, props: Some(child_props), replicate: None });
    run.on.insert("Run.done", vec![br(Cond::True, vec![Action::Fn(record)], Some(1), 0)]);
    run.on.insert("Poke", vec![br(Cond::True, vec![Action::Tell { state: 2, event: "Bump", with: With::Default, key: None }], None, 0)]);
    run.on.insert("Leave", vec![br(Cond::True, vec![], Some(1), 0)]);
    Engine::new(Spec {
        component: "Parent",
        states: vec![root, idle, run],
        data_init: json!({"limit": 2, "got": 0}),
        parse: untyped,
        to_json,
        view_events: vec!["Go", "Leave", "Poke", "SetLimit"],
        accepted: ["Go", "Leave", "Poke", "SetLimit"].into_iter().collect(),
        invariants: vec![("noTimeout", Cond::Not(Box::new(Cond::InChild(2, "Timeout"))))],
    })
    .unwrap()
}

fn check(got: &[Value], want: &[&str]) {
    assert_eq!(got.len(), want.len(), "number of steps");
    for (i, (g, w)) in got.iter().zip(want).enumerate() {
        let w: Value = serde_json::from_str(w).unwrap();
        assert_eq!(g, &w, "step {i}");
    }
}

#[test]
fn props_tell_and_output_match_the_python_trace() {
    let mut p = parent();
    p.send("Go", &json!({}), "view").unwrap();
    assert_eq!(p.view_model()["children"]["Run"]["props"], json!({"limit": 2}));
    p.send("SetLimit", &json!({}), "view").unwrap(); // props are computed again after the step
    assert_eq!(p.view_model()["children"]["Run"]["props"], json!({"limit": 3}));
    assert_eq!(p.data_at("Run"), Some(json!({"n": 0})));
    for _ in 0..3 {
        p.send("Poke", &json!({}), "view").unwrap();
    }
    assert!(p.is_in("Idle") && p.data_at("Run").is_none(), "the child is gone with its state");
    check(p.trace(), &[
        r#"{"changed": {}, "commands": [], "config": {"": ["Idle"]}, "event": "start", "fired": [], "outputs": [], "payload": {}, "source": "init", "step": 0, "t": 0}"#,
        r#"{"changed": {}, "commands": [], "config": {"": ["Run"], "Run": ["Counting"]}, "event": "Go", "fired": ["Idle -> Run"], "outputs": [], "payload": {}, "source": "view", "step": 1, "t": 0}"#,
        r#"{"changed": {"": {"limit": 3}}, "commands": [], "config": {"": ["Run"], "Run": ["Counting"]}, "event": "SetLimit", "fired": ["Parent -> (internal)"], "outputs": [], "payload": {}, "source": "view", "step": 2, "t": 0}"#,
        r#"{"changed": {"Run": {"n": 1}}, "commands": [], "config": {"": ["Run"], "Run": ["Counting"]}, "event": "Poke", "fired": ["Run -> (internal)", "Run: Counting -> (internal)"], "outputs": [], "payload": {}, "source": "view", "step": 3, "t": 0}"#,
        r#"{"changed": {"Run": {"n": 2}}, "commands": [], "config": {"": ["Run"], "Run": ["Counting"]}, "event": "Poke", "fired": ["Run -> (internal)", "Run: Counting -> (internal)"], "outputs": [], "payload": {}, "source": "view", "step": 4, "t": 0}"#,
        r#"{"changed": {"": {"got": 3}, "Run": {"n": 3}}, "commands": [{"cmd": "release", "from": "Run", "payload": {}, "port": "Dev"}], "config": {"": ["Idle"]}, "event": "Poke", "fired": ["Run -> (internal)", "Run: Counting -> (internal)", "Run: Counting -> Done", "Run -> Idle"], "outputs": [], "payload": {}, "source": "view", "step": 5, "t": 0}"#,
    ]);
}

#[test]
fn child_timer_is_cancelled_when_the_parent_leaves_the_state() {
    let mut p = parent();
    p.send("Go", &json!({}), "view").unwrap();
    p.advance(500).unwrap();
    p.send("Leave", &json!({}), "view").unwrap(); // stops the child: its exit actions run
    p.advance(1000).unwrap(); // t=1500: the child's timer (due 1000) must not fire
    assert_eq!(p.trace().len(), 3);
    p.send("Go", &json!({}), "view").unwrap(); // a fresh child, a fresh timer due at 2500
    p.advance(1000).unwrap();
    assert!(p.is_in_path("Run/Timeout"));
    check(p.trace(), &[
        r#"{"changed": {}, "commands": [], "config": {"": ["Idle"]}, "event": "start", "fired": [], "outputs": [], "payload": {}, "source": "init", "step": 0, "t": 0}"#,
        r#"{"changed": {}, "commands": [], "config": {"": ["Run"], "Run": ["Counting"]}, "event": "Go", "fired": ["Idle -> Run"], "outputs": [], "payload": {}, "source": "view", "step": 1, "t": 0}"#,
        r#"{"changed": {}, "commands": [{"cmd": "release", "from": "Run", "payload": {}, "port": "Dev"}], "config": {"": ["Idle"]}, "event": "Leave", "fired": ["Run -> Idle"], "outputs": [], "payload": {}, "source": "view", "step": 2, "t": 500}"#,
        r#"{"changed": {}, "commands": [], "config": {"": ["Run"], "Run": ["Counting"]}, "event": "Go", "fired": ["Idle -> Run"], "outputs": [], "payload": {}, "source": "view", "step": 3, "t": 1500}"#,
        r#"{"changed": {}, "commands": [{"cmd": "release", "from": "Run", "payload": {}, "port": "Dev"}], "config": {"": ["Run"], "Run": ["Timeout"]}, "event": "after Counting", "fired": ["Run: Counting -> Timeout"], "outputs": [], "payload": {}, "source": "timer", "step": 4, "t": 2500, "violations": ["noTimeout"]}"#,
    ]);
}

#[test]
fn targeted_events_reach_only_their_component() {
    let mut p = parent();
    p.send("Go", &json!({}), "view").unwrap();
    p.send_to(Some("Run"), "Bump", &json!({}), "view").unwrap();
    assert_eq!(p.data_at("Run"), Some(json!({"n": 1})));
    p.send_to(Some("Run"), "Go", &json!({}), "view").unwrap(); // the child does not accept Go
    assert_eq!(p.trace().last().unwrap()["ignored"], json!(true));
    p.send_to(Some("Nobody"), "Bump", &json!({}), "view").unwrap();
    assert_eq!(p.trace().last().unwrap()["ignored"], json!(true));
    p.send_to(Some(""), "Leave", &json!({}), "view").unwrap(); // "" is the top component
    assert!(p.is_in("Idle"));
    assert_eq!(p.view_model()["children"], json!({}));
}
