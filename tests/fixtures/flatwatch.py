def incSec(d, c): return {**d, "sec": 0}
def incMin(d, c): return {**d, "min": (d["min"] + 1) % 60}
def incHr(d, c): return {**d, "hr": (d["hr"] + 1) % 24}
def incT1Hr(d, c): return {**d, "t1h": (d["t1h"] + 1) % 24}
def incT1Min(d, c): return {**d, "t1m": (d["t1m"] + 1) % 60}
def glow(d, c): return {**d, "glows": d["glows"] + 1}
def countIdle(d, c): return {**d, "idle": d["idle"] + 1}
