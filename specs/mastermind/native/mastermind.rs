// Native Rust bodies for the Mastermind functions without a CEL body.
// Written by hand against the signatures in the generated src/native.rs; checked by the golden traces.
use crate::types::{Colour, Data, Guess};

pub fn unplace(d: &Data) -> Data {
    let mut out = d.clone();
    out.draft.pop();
    out
}

pub fn submit(d: &Data) -> Data {
    let black = d.draft.iter().zip(&d.secret).filter(|(p, s)| p == s).count() as i32;
    let count = |v: &[Colour], c: &Colour| v.iter().filter(|x| *x == c).count();
    let mut colours = d.draft.clone();
    colours.sort();
    colours.dedup();
    let common: usize = colours.iter().map(|c| count(&d.draft, c).min(count(&d.secret, c))).sum();
    let mut out = d.clone();
    out.guesses.push(Guess { pegs: d.draft.clone(), black, white: common as i32 - black });
    out.draft.clear();
    out
}
