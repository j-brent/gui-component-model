def count(d, c): return {**d, "opens": d["opens"] + 2}
def lock(d, c): return {**d, "locked": True}
def unlock(d, c): return {**d, "locked": False}
def isLocked(d, c): return d["locked"]
def canOpen(d, c): return not d["locked"]
def bump(d, c): return {**d, "bumps": d["bumps"] + 1}
