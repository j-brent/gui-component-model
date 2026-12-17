// Native C++ bodies for the editor functions without a CEL body (core CEL has no string search).
// Written by hand against generated/editor_native.hpp; checked by the golden traces. Searching
// UTF-8 bytes finds the same occurrences as searching code points, because UTF-8 is
// self-synchronising.
#include <string>

#include "editor_native.hpp"

namespace editor::native {

void replaceAll(::editor::EditorData& out, const ::editor::EditorData& d) {
    const std::string& q = d.query();
    if (q.empty()) return;
    std::string r;
    const std::string& t = d.text();
    size_t from = 0;
    for (size_t at; (at = t.find(q, from)) != std::string::npos; from = at + q.size())
        r.append(t, from, at - from).append(d.replacement());
    r.append(t, from, std::string::npos);
    out.set_text(r);
}

void textInfo(::editor::TextInfo& out, const ::editor::EditorData& d) {
    const std::string& q = d.query();
    const std::string& t = d.text();
    int hits = 0;
    if (!q.empty())
        for (size_t at = t.find(q); at != std::string::npos; at = t.find(q, at + q.size())) ++hits;
    int lines = 1, chars = 0;
    for (unsigned char c : t) {
        if (c == '\n') ++lines;
        if ((c & 0xC0) != 0x80) ++chars;      // not a continuation byte: a code point starts here
    }
    out.set_hits(hits);
    out.set_lines(lines);
    out.set_chars(chars);
}

}  // namespace editor::native
