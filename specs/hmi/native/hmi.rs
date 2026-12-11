// Native Rust body for the one Machine function without a CEL body (specs/hmi/hmi.yaml).
// Written by hand against the signature in the generated src/native.rs; checked by the golden traces.
use crate::types::{MachineData, Upload};

/// -> {results: the sets of every batch in the outbox, in order}
pub fn outboxUpload(d: &MachineData) -> Upload {
    Upload { results: d.outbox.iter().flat_map(|b| b.sets.iter().cloned()).collect() }
}
