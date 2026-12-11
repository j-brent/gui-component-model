//! Step-rule checks the Mastermind traces do not cover: the Rules component of
//! tests/fixtures/rules.yaml, built by hand. The expected trace lines are those of the Python
//! interpreter (rcm/runtime.py) for the same inputs. Run: cargo test (in rcm/hosts/rust).

use rcm_engine::engine::{Action, Branch, Cond, Engine, In, Kind, Spec, State};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
struct Data {
    n: i32,
    m: i32,
}

// `Place` checks enum payloads the way protobuf JSON does: a name or a number, nothing else.
rcm_engine::proto_enum!(Hue { Red = 0 => "red", Blue = 1 => "blue" });

#[derive(Clone, Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
struct Place {
    colour: Hue,
}

enum Payload {
    Place(Place),
}

fn parse(name: &str, v: &Value) -> Result<Option<Payload>, String> {
    match name {
        "Place" => Place::deserialize(v).map(|p| Some(Payload::Place(p))).map_err(|e| e.to_string()),
        _ => Ok(None),
    }
}

fn to_json(p: &Payload) -> Value {
    match p {
        Payload::Place(x) => serde_json::to_value(x).unwrap(),
    }
}

fn inc_n(cx: &In<Data, Payload>) -> Result<Data, String> {
    Ok(Data { n: cx.d.n + 1, ..cx.d.clone() })
}
fn inc_m(cx: &In<Data, Payload>) -> Result<Data, String> {
    Ok(Data { m: cx.d.m + 1, ..cx.d.clone() })
}
fn m_small(cx: &In<Data, Payload>) -> Result<bool, String> {
    Ok(cx.d.m < 1)
}

fn br(actions: Vec<Action<Data, Payload>>, target: Option<usize>, ms: i64) -> Branch<Data, Payload> {
    Branch { cond: Cond::True, actions, target, ms, history: false }
}

/// Rules (parallel): A { A1 (after 1000: incM -> A2; Leave -> A2; Clash: incN), A2 (Go -> A1) },
///                   B { B1 (Clash: incN) }.  Optionally the invariant mSmall: m < 1.
fn rules(with_invariant: bool) -> Engine<Data, Payload> {
    let mut s0 = State::new("Rules", None, 0, 0, Kind::And);
    s0.children = vec![1, 4];
    let mut a = State::new("A", Some(0), 1, 1, Kind::Xor);
    a.initial = Some(2);
    a.children = vec![2, 3];
    let mut a1 = State::new("A1", Some(1), 2, 2, Kind::Atomic);
    a1.after = vec![br(vec![Action::Fn(inc_m)], Some(3), 1000)];
    a1.on.insert("Leave", vec![br(vec![], Some(3), 0)]);
    a1.on.insert("Clash", vec![br(vec![Action::Fn(inc_n)], None, 0)]);
    let mut a2 = State::new("A2", Some(1), 2, 3, Kind::Atomic);
    a2.on.insert("Go", vec![br(vec![], Some(2), 0)]);
    let mut b = State::new("B", Some(0), 1, 4, Kind::Xor);
    b.initial = Some(5);
    b.children = vec![5];
    let mut b1 = State::new("B1", Some(4), 2, 5, Kind::Atomic);
    b1.on.insert("Clash", vec![br(vec![Action::Fn(inc_n)], None, 0)]);
    let spec = Spec {
        component: "Rules",
        states: vec![s0, a, a1, a2, b, b1],
        data_init: json!({"n": 0, "m": 0}),
        parse,
        to_json,
        view_events: vec!["Clash", "Go", "Leave", "Place"],
        accepted: ["Clash", "Go", "Leave", "Place"].into_iter().collect(),
        invariants: if with_invariant { vec![("mSmall", Cond::Fn(m_small))] } else { vec![] },
    };
    Engine::new(spec).unwrap()
}

fn line(s: &str) -> Value {
    serde_json::from_str(s).unwrap()
}

#[test]
fn timers_match_the_python_trace() {
    let mut e = rules(false);
    e.advance(600).unwrap();
    e.send("Leave", &json!({}), "view").unwrap();
    e.send("Go", &json!({}), "view").unwrap(); // re-enter A1 at t=600: new timer due at 1600
    e.advance(500).unwrap(); // t=1100: the old timer (due 1000) must not fire
    assert!(e.is_in("A1") && e.data()["m"] == 0, "stale timer is ignored after exit and re-entry");
    e.advance(500).unwrap(); // t=1600: the new one fires
    let want = [
        r#"{"changed": {}, "commands": [], "config": {"": ["A1", "B1"]}, "event": "start", "fired": [], "outputs": [], "payload": {}, "source": "init", "step": 0, "t": 0}"#,
        r#"{"changed": {}, "commands": [], "config": {"": ["A2", "B1"]}, "event": "Leave", "fired": ["A1 -> A2"], "outputs": [], "payload": {}, "source": "view", "step": 1, "t": 600}"#,
        r#"{"changed": {}, "commands": [], "config": {"": ["A1", "B1"]}, "event": "Go", "fired": ["A2 -> A1"], "outputs": [], "payload": {}, "source": "view", "step": 2, "t": 600}"#,
        r#"{"changed": {"": {"m": 1}}, "commands": [], "config": {"": ["A2", "B1"]}, "event": "after A1", "fired": ["A1 -> A2"], "outputs": [], "payload": {}, "source": "timer", "step": 3, "t": 1600}"#,
    ];
    let got = e.trace();
    assert_eq!(got.len(), want.len());
    for (g, w) in got.iter().zip(want) {
        assert_eq!(g, &line(w));
    }
}

#[test]
fn timer_fires_after_its_delay() {
    let mut e = rules(false);
    e.advance(999).unwrap();
    assert!(e.is_in("A1"));
    e.advance(1).unwrap();
    assert!(e.is_in("A2") && e.data()["m"] == 1);
}

#[test]
fn write_conflict_between_regions_is_an_error() {
    let mut e = rules(false);
    let err = e.send("Clash", &json!({}), "view").unwrap_err();
    assert!(err.0.contains("wrote [\"n\"]"), "{}", err.0);
}

#[test]
fn invariant_violations_are_traced() {
    let mut e = rules(true);
    e.advance(1000).unwrap();
    assert_eq!(e.trace().last().unwrap()["violations"], json!(["mSmall"]));
    assert!(e.trace()[0].get("violations").is_none());
}

#[test]
fn ignored_events_and_payload_types() {
    let mut e = rules(false);
    e.send("Nope", &json!({}), "view").unwrap();
    assert_eq!(e.trace().last().unwrap()["ignored"], json!(true));
    e.send("Place", &json!({"colour": 1}), "view").unwrap(); // a number is a valid enum value
    let err = e.send("Place", &json!({"colour": "purple"}), "view").unwrap_err();
    assert!(err.0.contains("purple"), "{}", err.0);
    let err = e.send("Place", &json!({"color": "red"}), "view").unwrap_err();
    assert!(err.0.contains("color"), "{}", err.0);
}

#[test]
fn view_model_shape() {
    let e = rules(false);
    let vm = e.view_model();
    assert_eq!(vm["state"]["A1"], json!(true));
    assert_eq!(vm["state"]["A2"], json!(false));
    assert_eq!(vm["enabled"]["Leave"], json!(true));
    assert_eq!(vm["enabled"]["Go"], json!(false));
    assert_eq!(vm["data"], json!({"n": 0, "m": 0}));
    assert_eq!(vm["props"], json!({}));
    assert_eq!(vm["children"], json!({}));
}
