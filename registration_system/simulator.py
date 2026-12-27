"""Mock university registration system: the "world" side.

This file is for the person running the demo, NOT for the hunting agent.
The agent only uses registration.py.

    python simulator.py status                     show the current day and all seats
    python simulator.py next-day                   move the simulated world one day ahead
    python simulator.py set 20417 04 --free 1      change seats by hand (live demo)
    python simulator.py set 20417 lecture --free 0
    python simulator.py reset                      back to day 1

The world also advances by itself: one simulated day per real calendar day,
so a run scheduled for tomorrow morning finds new data with nobody present.
"""

import argparse
import json
import os
import random
import sys
from datetime import date, timedelta
from pathlib import Path

DEFAULT_DATA_DIR = Path(__file__).resolve().parent / "data"


class SystemUnavailable(Exception):
    """The mock system's data is missing or damaged."""


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SystemUnavailable(f"missing file: {path.name}")
    except json.JSONDecodeError as err:
        raise SystemUnavailable(f"damaged file: {path.name} ({err})")


def save_state(data_dir, state):
    target = data_dir / "state.json"
    temp = data_dir / "state.json.tmp"
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, target)


def new_state(data_dir, today):
    initial = read_json(data_dir / "initial_state.json")
    window = initial["window"]
    return {
        "notice": initial["notice"],
        "semester": initial["semester"],
        "day": 1,
        "system_date": today.isoformat(),
        "registration_opens": (today - timedelta(days=window["opened_days_ago"])).isoformat(),
        "registration_closes": (today + timedelta(days=window["closes_in_days"])).isoformat(),
        "auto_advance": initial.get("auto_advance", True),
        "last_real_date": today.isoformat(),
        "registration": None,
        "courses": initial["courses"],
    }


def find_unit(state, course_id, unit):
    """Return the lecture or practice-group record, or raise KeyError."""
    course = state["courses"][course_id]
    return course["lecture"] if unit == "lecture" else course["groups"][unit]


def set_enrolled(state, course_id, unit, enrolled):
    record = find_unit(state, course_id, unit)
    if not 0 <= enrolled <= record["capacity"]:
        raise ValueError(f"enrolled must be between 0 and {record['capacity']}")
    record["enrolled"] = enrolled


def drift(state, scripted_courses):
    """Small repeatable day-to-day changes in courses the scenario does not control."""
    for course_id, course in state["courses"].items():
        if course_id in scripted_courses:
            continue
        rng = random.Random(f"{course_id}-{state['day']}")
        for record in filter(None, [course.get("lecture"), *course["groups"].values()]):
            moved = record["enrolled"] + rng.choice([-1, 0, 0, 1])
            record["enrolled"] = max(0, min(record["capacity"], moved))


def advance_one_day(state, scenario):
    state["day"] += 1
    state["system_date"] = (date.fromisoformat(state["system_date"]) + timedelta(days=1)).isoformat()
    days = scenario["days"]
    scripted = days.get(str(state["day"]))
    past_script = not days or state["day"] > max(int(d) for d in days)
    scripted_courses = {key.split("/")[0] for d in days.values() for key in d["set_enrolled"]}
    # Once the script has run out, its courses drift like any other.
    drift(state, set() if past_script else scripted_courses)
    if scripted:
        for key, enrolled in scripted["set_enrolled"].items():
            course_id, unit = key.split("/")
            set_enrolled(state, course_id, unit, enrolled)


def load_scenario(data_dir):
    path = data_dir / "scenario.json"
    return read_json(path) if path.exists() else {"days": {}}


def load_current_state(data_dir, today=None):
    """Load the state, creating it or catching up with the real calendar if needed."""
    today = today or date.today()
    if not (data_dir / "state.json").exists():
        state = new_state(data_dir, today)
        save_state(data_dir, state)
        return state

    state = read_json(data_dir / "state.json")
    elapsed = (today - date.fromisoformat(state["last_real_date"])).days
    if state["auto_advance"] and elapsed > 0:
        scenario = load_scenario(data_dir)
        for _ in range(elapsed):
            advance_one_day(state, scenario)
        state["last_real_date"] = today.isoformat()
        save_state(data_dir, state)
    return state


def print_status(state):
    print(f"יום {state['day']} | תאריך במערכת: {state['system_date']} | "
          f"ההרשמה נסגרת: {state['registration_closes']}")
    current = state["registration"]
    print(f"רישום פעיל: קורס {current['course']}, תרגול {current['group']}, מתאריך {current['registered_on']}"
          if current else "רישום פעיל: אין")
    for course_id, course in state["courses"].items():
        lecture = course.get("lecture")
        print(f"\n{course_id} {course['name']}")
        if lecture:
            print(f"  הרצאה    {lecture['day']} {lecture['start']}-{lecture['end']}  "
                  f"פנוי: {lecture['capacity'] - lecture['enrolled']}")
        for group_id, group in course["groups"].items():
            print(f"  תרגול {group_id} {group['day']} {group['start']}-{group['end']}  "
                  f"פנוי: {group['capacity'] - group['enrolled']}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Control the mock registration system")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    commands.add_parser("next-day")
    commands.add_parser("reset")
    setter = commands.add_parser("set")
    setter.add_argument("course")
    setter.add_argument("unit", help='practice group number, or "lecture"')
    setter.add_argument("--free", type=int, required=True, help="number of free seats")
    args = parser.parse_args()

    try:
        if args.command == "reset":
            state = new_state(args.data_dir, date.today())
            save_state(args.data_dir, state)
        else:
            state = load_current_state(args.data_dir)

        if args.command == "next-day":
            advance_one_day(state, load_scenario(args.data_dir))
            save_state(args.data_dir, state)
        elif args.command == "set":
            try:
                capacity = find_unit(state, args.course, args.unit)["capacity"]
                set_enrolled(state, args.course, args.unit, capacity - args.free)
            except KeyError:
                sys.exit(f"לא נמצא: קורס {args.course}, קבוצה {args.unit}")
            except ValueError:
                sys.exit(f"מספר המקומות הפנויים חייב להיות בין 0 ל-{capacity}")
            save_state(args.data_dir, state)
    except SystemUnavailable as err:
        sys.exit(f"המערכת המדומה לא זמינה: {err}")

    print_status(state)


if __name__ == "__main__":
    main()
