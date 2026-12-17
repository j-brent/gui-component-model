def heat(d, c): return {**d, "hot": True}
def mark(d, c): return {**d, "marks": d["marks"] + 1}
def ping(d, c): return {**d, "pings": d["pings"] + 1}
def hot(d, c): return d["hot"]
