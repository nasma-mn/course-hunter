"""Test lab: plays a scripted student and registration system against the skill.

    python lab.py build --round 1             create round1/ with a fresh folder for every case
    python lab.py next case1 --round 1        reveal the next thing that happens in a case

The agent under test sees one step at a time and must write its reply to the student in
replies/NN.md before the next step is revealed. It never sees cases.json.
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

LAB = Path(__file__).resolve().parent
PROJECT = LAB.parent
SYSTEM = PROJECT / "registration_system"


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def as_enrolled(initial, free_seats):
    """Cases are written as free seats; the simulator stores enrolled students."""
    result = {}
    for key, free in free_seats.items():
        course_id, unit = key.split("/")
        course = initial["courses"][course_id]
        record = course["lecture"] if unit == "lecture" else course["groups"][unit]
        result[key] = record["capacity"] - free
    return result


def build(round_dir, cases):
    if round_dir.exists():
        sys.exit(f"{round_dir.name} already exists")
    for name, case in cases.items():
        folder = round_dir / name
        for sub in ("agent", "data", "replies"):
            (folder / sub).mkdir(parents=True)
        shutil.copy(PROJECT / "agent" / "AGENT.md", folder / "agent")
        write(folder / "agent" / "config.json",
              {"registration_script": "../../../../registration_system/registration.py", "data_dir": "../data"})
        initial = json.loads((SYSTEM / "data" / "initial_state.json").read_text(encoding="utf-8"))
        days = {day: {"set_enrolled": as_enrolled(initial, seats)} for day, seats in case["days"].items()}
        # Keep the courses of this case under the script's control for the whole case.
        days["99"] = {"set_enrolled": as_enrolled(initial, {"20417/lecture": 0, **case["start"]})}
        for key, enrolled in as_enrolled(initial, case["start"]).items():
            course_id, unit = key.split("/")
            course = initial["courses"][course_id]
            (course["lecture"] if unit == "lecture" else course["groups"][unit])["enrolled"] = enrolled
        write(folder / "data" / "initial_state.json", {**initial, "auto_advance": False})
        write(folder / "data" / "scenario.json", {"days": days})
        (folder / ".step").write_text("0", encoding="utf-8")
    print("built", round_dir.name)


def step(folder, steps):
    done = int((folder / ".step").read_text(encoding="utf-8"))
    reply = folder / "replies" / f"{done:02}.md"
    if done and not reply.exists():
        sys.exit(f"First write your reply to the student for step {done} in replies/{done:02}.md")
    if done == len(steps):
        print("CASE FINISHED. Nothing more will happen.")
        return
    current = steps[done]
    if "day" in current:
        subprocess.run([sys.executable, "-B", str(SYSTEM / "simulator.py"), "--data-dir", str(folder / "data"),
                        "next-day"], check=True, capture_output=True)
        print(f"STEP {done + 1}: It is 07:00 on a new day. The student is not present. Do the daily run.")
    else:
        print(f"STEP {done + 1}: The student writes: {current['student']}")
    (folder / ".step").write_text(str(done + 1), encoding="utf-8")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build").add_argument("--round", required=True)
    stepper = commands.add_parser("next")
    stepper.add_argument("case")
    stepper.add_argument("--round", required=True)
    args = parser.parse_args()
    cases = json.loads((LAB / "cases.json").read_text(encoding="utf-8"))
    round_dir = LAB / f"round{args.round}"
    if args.command == "build":
        build(round_dir, cases)
    else:
        step(round_dir / args.case, cases[args.case]["steps"])


if __name__ == "__main__":
    main()
