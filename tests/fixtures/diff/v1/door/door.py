def count(d, c): return {**d, "opens": d["opens"] + 1}
def lock(d, c): return {**d, "locked": True}
def unlock(d, c): return {**d, "locked": False}
def isLocked(d, c): return d["locked"]
def canOpen(d, c): return not d["locked"]
