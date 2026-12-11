//! Protobuf JSON form for generated plain Rust types (no protobuf runtime needed).
//!
//! The generated structs carry `#[serde(default, deny_unknown_fields)]` and print every field,
//! which is the form the traces use (`always_print_fields_with_no_presence`, proto field names).
//! Enums print as their value names and parse from a name or a number, as protobuf JSON does.
//! 64-bit integers print as strings and parse from a string or a number.

/// Implemented by generated enums through [`proto_enum!`].
pub trait ProtoEnum: Sized + Copy {
    fn name(self) -> &'static str;
    fn number(self) -> i32;
    fn from_name(s: &str) -> Option<Self>;
    fn from_number(n: i32) -> Option<Self>;
}

/// `proto_enum!(Colour { Red = 0 => "red", ... })` declares the enum with serde and CEL support.
#[macro_export]
macro_rules! proto_enum {
    ($name:ident { $first:ident = $fv:literal => $fs:literal $(, $var:ident = $v:literal => $s:literal)* $(,)? }) => {
        #[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Default)]
        #[repr(i32)]
        pub enum $name { #[default] $first = $fv, $($var = $v),* }

        impl $crate::pbjson::ProtoEnum for $name {
            fn name(self) -> &'static str { match self { $name::$first => $fs, $($name::$var => $s),* } }
            fn number(self) -> i32 { self as i32 }
            fn from_name(s: &str) -> Option<Self> { match s { $fs => Some($name::$first), $($s => Some($name::$var),)* _ => None } }
            fn from_number(n: i32) -> Option<Self> { match n { $fv => Some($name::$first), $($v => Some($name::$var),)* _ => None } }
        }

        impl $crate::cel::CelInt for $name {
            fn to_i64(self) -> i64 { self as i32 as i64 }
            fn from_i64(v: i64) -> $crate::cel::CelResult<Self> {
                i32::try_from(v).ok().and_then(<$name as $crate::pbjson::ProtoEnum>::from_number)
                    .ok_or_else(|| format!("{} is not a value of enum {}", v, stringify!($name)))
            }
        }

        impl $crate::serde::Serialize for $name {
            fn serialize<S: $crate::serde::Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
                s.serialize_str($crate::pbjson::ProtoEnum::name(*self))
            }
        }

        impl<'de> $crate::serde::Deserialize<'de> for $name {
            fn deserialize<D: $crate::serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
                $crate::pbjson::deserialize_enum(d, stringify!($name))
            }
        }
    };
}

pub fn deserialize_enum<'de, E: ProtoEnum, D: serde::Deserializer<'de>>(d: D, what: &'static str) -> Result<E, D::Error> {
    use serde::de::Error;
    let v = serde_json::Value::deserialize(d)?;
    let found = match &v {
        serde_json::Value::String(s) => E::from_name(s),
        serde_json::Value::Number(n) => n.as_i64().and_then(|n| i32::try_from(n).ok()).and_then(E::from_number),
        _ => None,
    };
    found.ok_or_else(|| D::Error::custom(format!("invalid value {v} for enum {what}")))
}

use serde::Deserialize;

/// `#[serde(with = "rcm_engine::pbjson::i64_str")]` for int64 / uint64 fields.
pub mod i64_str {
    use serde::{de::Error, Deserialize, Deserializer, Serializer};

    pub fn serialize<T: ToString, S: Serializer>(v: &T, s: S) -> Result<S::Ok, S::Error> {
        s.serialize_str(&v.to_string())
    }

    pub fn deserialize<'de, T: std::str::FromStr, D: Deserializer<'de>>(d: D) -> Result<T, D::Error> {
        let v = serde_json::Value::deserialize(d)?;
        let s = match &v {
            serde_json::Value::String(s) => s.clone(),
            serde_json::Value::Number(n) => n.to_string(),
            _ => return Err(D::Error::custom(format!("invalid 64-bit integer {v}"))),
        };
        s.parse().map_err(|_| D::Error::custom(format!("invalid 64-bit integer {v}")))
    }
}

/// The same for repeated int64 / uint64 fields.
pub mod vec_i64_str {
    use serde::{Deserialize, Deserializer, Serializer};

    pub fn serialize<T: ToString, S: Serializer>(v: &[T], s: S) -> Result<S::Ok, S::Error> {
        s.collect_seq(v.iter().map(|x| x.to_string()))
    }

    pub fn deserialize<'de, T: std::str::FromStr, D: Deserializer<'de>>(d: D) -> Result<Vec<T>, D::Error> {
        #[derive(serde::Deserialize)]
        struct W<T: std::str::FromStr>(#[serde(deserialize_with = "super::i64_str::deserialize")] T);
        let v: Vec<W<T>> = Vec::deserialize(d)?;
        Ok(v.into_iter().map(|w| w.0).collect())
    }
}
