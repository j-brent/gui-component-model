// Native Rust bodies for the editor functions without a CEL body (core CEL has no string search).
// Written by hand against the signatures in the generated src/native.rs; checked by the golden traces.
use crate::types::{EditorData, TextInfo};

pub fn replaceAll(d: &EditorData) -> EditorData {
    let mut out = d.clone();
    if !d.query.is_empty() {
        out.text = d.text.replace(&d.query, &d.replacement);
    }
    out
}

pub fn textInfo(d: &EditorData) -> TextInfo {
    let hits = if d.query.is_empty() { 0 } else { d.text.matches(&d.query).count() as i32 };
    TextInfo { hits, lines: d.text.matches('\n').count() as i32 + 1, chars: d.text.chars().count() as i32 }
}
