// Small helpers used by C++ code translated from CEL (written once).
#pragma once

#include <climits>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

#include <google/protobuf/message.h>

namespace rcm {

// A function input as its declared message type; an absent input (no payload, no props) is the
// type's default message, as in the Python target, where it is parsed from {}.
template <class T>
const T& as(const google::protobuf::Message* m) {
    if (!m) return T::default_instance();
    if (m->GetDescriptor() != T::descriptor())
        throw std::runtime_error("input is a " + m->GetTypeName() + ", the function expects " + T::descriptor()->full_name());
    return static_cast<const T&>(*m);
}

// ---- lists of integers (and enums)
template <class R>
std::vector<int64_t> vec(const R& r) { return std::vector<int64_t>(r.begin(), r.end()); }
// CEL integer division and remainder: truncate toward zero (as C++ does); dividing by zero is an
// error, as is the one overflow (INT64_MIN / -1).
inline int64_t div(int64_t a, int64_t b) {
    if (b == 0) throw std::runtime_error("division by zero");
    if (a == INT64_MIN && b == -1) throw std::overflow_error("integer overflow");
    return a / b;
}
inline int64_t mod(int64_t a, int64_t b) {
    if (b == 0) throw std::runtime_error("modulus by zero");
    if (a == INT64_MIN && b == -1) return 0;
    return a % b;
}
inline std::vector<int64_t> vec(const std::vector<int64_t>& v) { return v; }

inline std::vector<int64_t> concat(std::vector<int64_t> a, const std::vector<int64_t>& b) {
    a.insert(a.end(), b.begin(), b.end());
    return a;
}

// ---- lists of messages: a repeated field or a std::vector<T>, concatenated into a std::vector<T>
template <class T, class R>
std::vector<T> mvec(const R& r) { return std::vector<T>(r.begin(), r.end()); }

template <class T, class A, class B>
std::vector<T> mconcat(const A& a, const B& b) {
    std::vector<T> out(a.begin(), a.end());
    out.insert(out.end(), b.begin(), b.end());
    return out;
}

template <class R>
auto at(const R& r, int64_t i) -> decltype(r.Get(0)) {
    if (i < 0 || i >= r.size()) throw std::out_of_range("CEL index out of range");
    return r.Get(int(i));
}
inline int64_t at(const std::vector<int64_t>& v, int64_t i) {
    if (i < 0 || i >= int64_t(v.size())) throw std::out_of_range("CEL index out of range");
    return v[size_t(i)];
}
template <class T>
const T& at(const std::vector<T>& v, int64_t i) {
    if (i < 0 || i >= int64_t(v.size())) throw std::out_of_range("CEL index out of range");
    return v[size_t(i)];
}

}  // namespace rcm
