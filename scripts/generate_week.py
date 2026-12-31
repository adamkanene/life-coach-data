"""Build this week's and next week's training into data/weekly-workouts.json.

Runs every Saturday night (GitHub Action). The target week is the one that contains
"tomorrow" in America/Chicago. The week after it is built too, so a late job never
leaves the dashboard empty on Sunday morning.

data/lift-program.json holds the 25-week plan: push/pull/legs, warm-up runs, one swim,
one bike and (from week 14) a Saturday long run. Weights come from maxes_lb, replaced by
any newer "New 1RM" saved on the dashboard. Weeks marked "locked" are left alone.

Usage: python scripts/generate_week.py [--date YYYY-MM-DD]
"""
import argparse, json, math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

DATA = Path(__file__).resolve().parent.parent / "data"
OUT = DATA / "weekly-workouts.json"
NAMES = {"squat": "Back squat", "bench": "Bench press", "deadlift": "Deadlift"}
REST = {"squat": "2.5 min", "bench": "2 min", "deadlift": "2.5 min"}


def round_to(x, step):
    return int(math.floor(x / step + 0.5) * step)


def mi(x):
    return f"{x:g} {'mile' if x == 1 else 'miles'}"


def current_maxes(program, lift_log):
    maxes = dict(program["maxes_lb"])
    for e in sorted(lift_log, key=lambda e: e.get("date", "")):
        lift, _, record = e.get("exercise", "").partition(" — ")
        if record == "new 1rm" and lift in maxes and e.get("value") and e["date"] > program["maxes_as_of"]:
            maxes[lift] = e["value"]
    return maxes


def main_lift(lift, wk, maxes, step):
    row = lambda sets, reps, pct, **kw: {"sets": sets, "reps": reps, "pct": pct, **kw,
                                         "lb": None if pct is None else round_to(maxes[lift] * pct / 100, step)}
    b = {"name": NAMES[lift], "lift": lift, "rest": REST[lift], "max_lb": maxes[lift]}
    if wk.get("test"):
        b["name"] += " — MAX TEST"
        b["rest"] = "2 min (ramp), 3 min (attempts)"
        b["rows"] = [row(1, r, p, label="Ramp") for r, p in ((5, 50), (3, 67), (2, 82), (1, 93), (1, 100))]
        b["rows"].append(row("Until it slows", 1, None, label="Attempts"))
        b["note"] = "Add 5 lb per single and stop when one grinds. Use a spotter or safeties."
        b["record"] = "New 1RM"
    else:
        m = wk["main"]
        sets = max(2, m["sets"] - 1) if lift == "deadlift" else m["sets"]
        b["rows"] = [row(sets, m["reps"], m["pct"])]
        b["note"] = "Do 2 or 3 lighter sets first. Every rep should be clean, with 1 or 2 left in you."
    return b


def build_sessions(wk, maxes, step):
    n = wk["accessory_sets"]
    item = lambda name, scheme: {"name": name, "scheme": scheme}
    pull = wk["pull_run_mi"]
    split = pull > 2  # past 2 miles, only 1 mile goes before deadlifts
    ohp = {"name": "Overhead press", "lift": "ohp", "rest": "90 s", "max_lb": maxes["ohp"],
           "rows": [{"sets": n, "reps": 6, "pct": wk["ohp_pct"], "lb": round_to(maxes["ohp"] * wk["ohp_pct"] / 100, step)}]}
    defs = [
        ("legs", 1, "Legs", "Monday", "squat", [], 1, [
            item("Leg press", f"{n} x 10, rest 90 s"),
            item("Superset: leg curl / calf raise", f"{n} x 10 / {n} x 15, rest 60 s")],
         [item("Superset: hanging knee raise / side plank", f"{n} x 10 / {n} x 30 s each side")]),
        ("push", 2, "Push", "Wednesday", "bench", [ohp], wk["push_run_mi"], [
            item("Superset: incline DB press / lateral raise", f"{n} x 8-10 / {n} x 15, rest 60 s")],
         [item("Superset: triceps pushdown / dead bug", f"{n} x 12 / {n} x 10 each side")]),
        ("pull", 3, "Pull", "Friday", "deadlift", [], 1 if split else pull, [
            item("Strict pull-ups", f"{n} x 5-8, rest 90 s"),
            item("Superset: chest-supported row / face pull", f"{n} x 8-10 / {n} x 15, rest 60 s")],
         [item("Superset: DB curl / Pallof press", f"{n} x 10 / {n} x 10 each side")]),
    ]
    out = []
    for key, sid, title, day, lift, extra, run, acc, fin in defs:
        if key in wk.get("skip", []):
            continue
        if wk["week"] == 25:  # keep Friday and Saturday free before the race
            day = {"push": "Monday", "pull": "Wednesday"}[key]
        if key == "pull" and split:
            fin = fin + [item("Rest of your run", f"{mi(pull - 1)}, easy")]
        out.append({"id": sid, "title": f"Session {sid} — {title}",
                    "focus": f"Suggested day: {day}. About {35 if wk['week'] > 16 else 45} minutes after the run.",
                    "warmup": f"Run {mi(run)} on the treadmill at an easy pace.",
                    "main": [main_lift(lift, wk, maxes, step)] + extra, "accessories": acc, "finisher": fin})
    return out


def build_cardio(wk):
    swim = f"{wk['swim_yd']:,} yards: {', then '.join(s.replace('x', ' x ') for s in wk['swim_sets'])}. Rest 20 to 30 seconds between swims"
    if 18 <= wk["week"] <= 24:
        swim += ". Use open water if you can, never alone"
    bike = f"{wk['bike_min']} minutes, easy to steady"
    if wk.get("run_after_bike_mi"):
        bike += f", then run {mi(wk['run_after_bike_mi'])} right away"
    out = [{"mode": "Swim", "session": swim, "timing": "Suggested day: Tuesday"},
           {"mode": "Bike", "session": bike, "timing": "Suggested day: Thursday"}]
    if wk.get("long_run_mi"):
        out.append({"mode": "Long run", "session": f"{mi(wk['long_run_mi'])} at an easy pace", "timing": "Suggested day: Saturday"})
    return out


def build_rules(wk):
    w = wk["week"]
    rules = ["Move days as you need to, but keep squats and deadlifts at least 2 days apart.",
             "Don't bike the day after legs.",
             "Accessories: when you hit the top reps in every set, add a little weight next time."]
    if wk.get("test"):
        rules.insert(0, "Max week: test one lift on each lifting day and save it in the New 1RM box. New weights start next week.")
    if w == 14:
        rules.insert(0, "Food: training is longer now. Ask Claude to add about 200 calories a day, mostly carbs.")
    if w in (14, 15):
        rules.insert(0, "Swim check: if you can't swim 800 yards nonstop by April 17, add a second 20 to 30 minute swim each week or race the sprint.")
    if w == 24:
        rules.insert(0, "Food: stop dieting until the race. Ask Claude to set maintenance calories.")
    if w == 25:
        rules = ["Race is Sunday, June 27. Keep everything short and easy, and rest Friday and Saturday.", "No leg day this week."]
    return rules


def build_week(program, maxes, week_start):
    base = {"week_start": week_start.isoformat(), "week_end": (week_start + timedelta(days=6)).isoformat(),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    n = (week_start - date.fromisoformat(program["start_date"])).days // 7 + 1
    if not 1 <= n <= program["weeks_total"]:
        race = program["race"]
        msg = f"Race day: {race['name']}. Good luck!" if week_start.isoformat() == race["date"] else "Plan finished. Ask Claude to build the next one."
        return {**base, "week": 0, "status": "outside_block", "message": msg}
    wk = program["weeks"][n - 1]
    return {**base, "week": n, "weeks_total": program["weeks_total"], "theme": wk["theme"], "status": "active",
            "maxes_lb": maxes, "rules": build_rules(wk), "conditioning": build_cardio(wk),
            "sessions": build_sessions(wk, maxes, program["round_to_lb"])}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date")
    args = ap.parse_args()
    program = json.loads((DATA / "lift-program.json").read_text())
    maxes = current_maxes(program, json.loads((DATA / "lift-log.json").read_text()))
    target = date.fromisoformat(args.date) if args.date else datetime.now(ZoneInfo(program["timezone"])).date() + timedelta(days=1)
    first = target - timedelta(days=(target.weekday() + 1) % 7)  # back to Sunday
    out = json.loads(OUT.read_text()) if OUT.exists() else {"weeks": {}}
    for start in (first, first + timedelta(days=7)):
        key = start.isoformat()
        if start < date.fromisoformat(program["start_date"]) or out["weeks"].get(key, {}).get("locked"):
            print(f"{key}: left as is.")
            continue
        out["weeks"][key] = w = build_week(program, maxes, start)
        print(f"{key}: week {w['week']}, {w.get('theme', w.get('message'))}")
    out["program"] = program["name"]
    out["latest_week_start"] = first.isoformat()
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
