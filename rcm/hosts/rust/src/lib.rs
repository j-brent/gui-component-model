//! rcm_engine: the reactive component model for generated Rust apps (written once).
//!
//! - [`engine`]: the step rule, nested components, trace and view-model (same semantics as rcm/runtime.py)
//! - [`cel`]: helpers for Rust code translated from CEL bodies
//! - [`pbjson`]: protobuf JSON form for generated plain structs and enums
//! - [`view`]: view-model paths and the generated button table
//! - [`host`]: port adapters, headless replay, the command line
//! - `ui` (feature `egui`): drawing helpers and the eframe app around a generated view

pub mod cel;
pub mod engine;
pub mod host;
pub mod pbjson;
pub mod view;
#[cfg(feature = "egui")]
pub mod ui;

pub use serde;
pub use serde_json;
