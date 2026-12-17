"""Native Python bodies for the editor functions that have no CEL body (core CEL has no string
search). Pure: (data, ctx) -> new data or payload. Each has a C++ twin in native/editor.cpp and
a Rust twin in native/editor.rs; the golden traces check that the three agree."""


def replaceAll(d, c):
    q = d["query"]
    return {**d, "text": d["text"].replace(q, d["replacement"]) if q else d["text"]}


def textInfo(d, c):
    q, t = d["query"], d["text"]
    return {"hits": t.count(q) if q else 0, "lines": t.count("\n") + 1, "chars": len(t)}
