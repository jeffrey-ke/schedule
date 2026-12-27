"""render.py LIVE FIRST_DATE DAYS FROM TO   e.g. render.py live.toml 2026-12-14 7 16:00 22:00"""
import sys, pathlib, tomllib
from datetime import date, timedelta
from solve import clock

STEP = 15

live = tomllib.loads(pathlib.Path(sys.argv[1]).read_text())["entry"]
first, n, lo, hi = date.fromisoformat(sys.argv[2]), int(sys.argv[3]), sys.argv[4], sys.argv[5]
letter = {}  # each name's first letter that isn't taken
for name in dict.fromkeys(e["id"].split("@")[0] for e in live):
    letter[name] = next((c for c in name + name.upper() if c.isalpha() and c not in letter.values()), "?")
spans = [(clock(e["start"]), clock(e["end"]), letter[e["id"].split("@")[0]])
         for e in live if "start" in e and e.get("happened", True)]
w = 2 if clock(f"{first} {hi}") - clock(f"{first} {lo}") <= 8 * 60 else 1
per_hr = 60 // STEP * w
hours = range(int(lo[:2]), int(hi[:2]) + 1)
print(" " * 10 + "".join(f"{h:<{per_hr}}" for h in hours))
print(" " * 10 + "".join("|" + " " * (per_hr - 1) for h in hours))
for i in range(n):
    d = first + timedelta(days=i)
    row = ""
    for t in range(clock(f"{d} {lo}"), clock(f"{d} {hi}"), STEP):
        hit = [c for s, e, c in spans if s <= t < e]
        row += ("!" if len(hit) > 1 else hit[0] if hit else "·") * w
    print(f"{d:%a %m-%d} {row}")
