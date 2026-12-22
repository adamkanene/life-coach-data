"""Generate next week's 4 lifting sessions and write data/weekly-workouts.json.

Runs every Saturday night (GitHub Action). The target week is the one that
contains "tomorrow" in America/Chicago, so a Saturday-night run builds the week
that starts on Sunday.

Workouts come from data/squatober-library.json. data/lift-program.json holds an
8-week block_template: each week has 4 slots, and each slot lists library ids.
Block 1 uses the first id in every slot, block 2 the second, and so on (wrapping
around), so each block gets different Squatober workouts. Week 8 is peaking week
and its last session is max day. Blocks roll on automatically.

Usage: python scripts/generate_week.py [--date YYYY-MM-DD]
  --date: build the week containing this date instead.
"""
import argparse, json, math, re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
PROGRAM = ROOT / "data" / "lift-program.json"
OUT = ROOT / "data" / "weekly-workouts.json"
TOKEN = re.compile(r"\{(squat|bench|deadlift|ohp|incline):(\d+(?:\.\d+)?)\}")


def round_to(x, step):
    return int(math.floor(x / step + 0.5) * step)


def fill(text, maxes, step):
    """Turn tokens like {bench:40} into a weight, e.g. "90 lb"."""
    return TOKEN.sub(lambda m: f"{round_to(maxes[m.group(1)] * float(m.group(2)) / 100, step)} lb", text)


def block_position(program, week_start):
    """Return (block number starting at 1, week within block starting at 1), or None before the start."""
    start = date.fromisoformat(program["start_date"])
    n = (week_start - start).days // 7
    if n < 0:
        return None
    total = program["weeks_total"]
    return n // total + 1, n % total + 1


def build_session(sid, wid, workout, maxes, step):
    mains = []
    for b in workout["main"]:
        rows = []
        for r in b["rows"]:
            lb = round_to(maxes[b["lift"]] * r["pct"] / 100, step) if r.get("pct") is not None else None
            rows.append({**r, "lb": lb})
        m = {**b, "rows": rows, "max_lb": maxes[b["lift"]]}
        if "note" in m:
            m["note"] = fill(m["note"], maxes, step)
        mains.append(m)
    items = lambda xs: [{"name": fill(a["name"], maxes, step), "scheme": fill(a["scheme"], maxes, step)} for a in xs]
    s = {"id": sid, "workout_id": wid, "title": f"Session {sid} — {workout['name']}",
         "focus": f"{workout['focus']} · Squatober {workout['source']}",
         "warmup": workout.get("warmup", ""), "main": mains,
         "accessories": items(workout["accessories"]), "finisher": items(workout["finisher"])}
    if workout.get("note"):
        s["note"] = workout["note"]
    return s


def build_week(program, library, week_start):
    week_end = week_start + timedelta(days=6)
    total = program["weeks_total"]
    base = {"week_start": week_start.isoformat(), "week_end": week_end.isoformat(),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    end = program.get("program_end")
    if end and week_start > date.fromisoformat(end):
        base.update({"week": 0, "status": "outside_block",
                     "message": "Block finished. Send Claude your new maxes to build the next block."})
        return base
    pos = block_position(program, week_start)
    if pos is None:
        base.update({"week": 0, "status": "outside_block", "message": "Block has not started yet."})
        return base
    block, idx = pos
    tpl = next(w for w in program["block_template"] if w["week"] == idx)
    maxes, step = program["maxes_lb"], program.get("round_to_lb", 5)
    sessions = []
    for sid, slot in enumerate(tpl["slots"], start=1):
        wid = slot[(block - 1) % len(slot)]
        sessions.append(build_session(sid, wid, library[wid], maxes, step))
    base.update({"block": block, "week": idx, "weeks_total": total, "theme": tpl["theme"], "status": "active",
                 "maxes_lb": maxes, "rules": program["rules"],
                 "conditioning": program["conditioning"], "sessions": sessions})
    return base


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    args = ap.parse_args()
    program = json.loads(PROGRAM.read_text())
    library = json.loads((ROOT / program["library"]).read_text())["workouts"]
    if args.date:
        target = date.fromisoformat(args.date)
    else:
        target = datetime.now(ZoneInfo(program.get("timezone", "America/Chicago"))).date() + timedelta(days=1)
    week_start = target - timedelta(days=(target.weekday() + 1) % 7)  # back to Sunday

    if week_start < date.fromisoformat(program["rotation_start"]):
        print(f"{week_start} is before rotation_start ({program['rotation_start']}); "
              "those weeks belong to the old program. Nothing written.")
        return

    out = json.loads(OUT.read_text()) if OUT.exists() else {"weeks": {}}
    existing = out["weeks"].get(week_start.isoformat())
    if existing and existing.get("locked"):
        out["latest_week_start"] = week_start.isoformat()
        OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
        print(f"{week_start} is a hand-built (locked) week; left as is.")
        return
    out["program"] = program["name"]
    out["weeks"][week_start.isoformat()] = build_week(program, library, week_start)
    out["latest_week_start"] = week_start.isoformat()
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    w = out["weeks"][week_start.isoformat()]
    names = ", ".join(s["title"].split("— ", 1)[1] for s in w.get("sessions", []))
    print(f"Wrote block {w.get('block')} week {w['week']} ({w['week_start']} to {w['week_end']}): "
          f"{w.get('theme', w.get('status'))} — {names}")


if __name__ == "__main__":
    main()
