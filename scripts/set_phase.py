"""Point profile.json's current_phase at the phase phase_schedule says is in force today.

The dashboard reads phase_schedule itself. The iPhone widget and the Sunday grocery
list read current_phase, so this keeps them in step. Safe to run at any time.

Usage: python scripts/set_phase.py [--date YYYY-MM-DD]
"""
import argparse, json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from weekly_summary import phase_on

PROFILE = Path(__file__).resolve().parent.parent / "data" / "profile.json"

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.now(ZoneInfo("America/Chicago")).date().isoformat())
    day = ap.parse_args().date
    profile = json.loads(PROFILE.read_text())
    name = phase_on(profile, day)
    if name == profile["current_phase"]:
        print(f"{day}: already on {name}")
    else:
        profile["current_phase"] = name
        profile["goal"] = profile["phases"][name].get("goal", profile["goal"])
        PROFILE.write_text(json.dumps(profile) + "\n")
        print(f"{day}: switched to {name}")
