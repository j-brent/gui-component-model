//! Helpers used by Rust code translated from CEL (see rcm/cel_rust.py).
//!
//! CEL integers are 64-bit and overflow is an error, so arithmetic is checked. Errors are
//! returned as `Err(String)`, which the engine reports like a failed step.

pub type CelResult<T> = Result<T, String>;

/// A protobuf integer or enum value, seen by CEL as a 64-bit integer.
pub trait CelInt: Sized + Copy {
    fn to_i64(self) -> i64;
    fn from_i64(v: i64) -> CelResult<Self>;
}

macro_rules! cel_int {
    ($($t:ty),*) => {$(
        impl CelInt for $t {
            fn to_i64(self) -> i64 { self as i64 }
            fn from_i64(v: i64) -> CelResult<Self> {
                <$t>::try_from(v).map_err(|_| format!("{} does not fit {}", v, stringify!($t)))
            }
        }
    )*};
}
cel_int!(i32, i64, u32, u64);

/// A repeated integer or enum field (or an integer list literal) as a CEL list of int.
pub fn ints<T: CelInt>(v: &[T]) -> Vec<i64> {
    v.iter().map(|x| x.to_i64()).collect()
}

/// Back from CEL integers into the field's element type (an enum checks the value is defined).
pub fn from_ints<T: CelInt>(v: Vec<i64>) -> CelResult<Vec<T>> {
    v.into_iter().map(T::from_i64).collect()
}

/// List concatenation (integer lists as Vec<i64>, message lists as Vec of the struct).
pub fn concat<T>(mut a: Vec<T>, b: Vec<T>) -> Vec<T> {
    a.extend(b);
    a
}

pub fn at<T>(v: &[T], i: i64) -> CelResult<&T> {
    usize::try_from(i).ok().and_then(|i| v.get(i)).ok_or_else(|| format!("index {i} out of range (size {})", v.len()))
}

pub fn size<T>(v: &[T]) -> i64 {
    v.len() as i64
}

/// CEL size() of a string counts code points.
pub fn str_size(s: &str) -> i64 {
    s.chars().count() as i64
}

pub fn add(a: i64, b: i64) -> CelResult<i64> {
    a.checked_add(b).ok_or_else(|| "integer overflow".to_string())
}

pub fn sub(a: i64, b: i64) -> CelResult<i64> {
    a.checked_sub(b).ok_or_else(|| "integer overflow".to_string())
}

pub fn mul(a: i64, b: i64) -> CelResult<i64> {
    a.checked_mul(b).ok_or_else(|| "integer overflow".to_string())
}

/// CEL integer division: truncates toward zero; dividing by zero is an error.
pub fn div(a: i64, b: i64) -> CelResult<i64> {
    if b == 0 {
        return Err("division by zero".to_string());
    }
    a.checked_div(b).ok_or_else(|| "integer overflow".to_string())
}

/// CEL integer remainder: has the sign of the dividend; by zero is an error.
pub fn rem(a: i64, b: i64) -> CelResult<i64> {
    if b == 0 {
        return Err("modulus by zero".to_string());
    }
    Ok(a.wrapping_rem(b))
}
