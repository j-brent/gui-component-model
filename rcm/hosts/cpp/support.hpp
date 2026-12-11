// Small helpers used by C++ code translated from CEL (written once).
#pragma once

#include <cstdint>
#include <stdexcept>
#include <vector>

namespace rcm {

template <class R>
std::vector<int64_t> vec(const R& r) { return std::vector<int64_t>(r.begin(), r.end()); }
inline std::vector<int64_t> vec(const std::vector<int64_t>& v) { return v; }

inline std::vector<int64_t> concat(std::vector<int64_t> a, const std::vector<int64_t>& b) {
    a.insert(a.end(), b.begin(), b.end());
    return a;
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

}  // namespace rcm
