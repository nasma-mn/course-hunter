"""Prepares the live demo in course-hunter/demo. The real agent and its memory are not touched.

    python demo.py        reset: two mornings have passed, the third has begun and nobody has checked yet
    python demo.py run    backup without AI: the code alone does the third morning

Then open a Claude session in the demo folder and ask for the daily run.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"
AGENT, WORLD, SKILL = DEMO / "agent", DEMO / "registration_system", DEMO / ".claude" / "skills" / "course-hunter"
sys.path.insert(0, str(ROOT / "registration_system"))
sys.dont_write_bytecode = True

import simulator  # noqa: E402

INSTRUCTIONS = """# צייד הקורסים, הדגמה חיה

You are the "Course Hunter" agent described in `agent/AGENT.md`. The person writing to you is the student.
This is a live demo in front of a class. The registration system is a local mock and all data is synthetic.

- Use the `course-hunter` skill. `AGENT_DIR` is `agent`.
- Run its commands from this folder: `python -B .claude/skills/course-hunter/scripts/hunter.py --home agent daily`
- When the student asks for the daily run, or just says good morning, do the "Daily run" section of the skill once.
- When the student answers a question, apply the answer as the skill says.
- Write in Hebrew, short enough to be read from the back of a classroom.
- Do not open anything in `registration_system`. It would show what happens next.
"""


def daily():
    done = subprocess.run([sys.executable, "-B", str(SKILL / "scripts" / "hunter.py"), "--home", str(AGENT), "daily"],
                          capture_output=True, encoding="utf-8")
    result = json.loads(done.stdout)
    if done.returncode or result.get("state") != "ok" or "dashboard" not in result:
        sys.exit(f"The run failed: {result}")
    return result


def prepare():
    for folder in (AGENT, WORLD, SKILL):
        shutil.rmtree(folder, ignore_errors=True)
    shutil.copytree(ROOT / "skill" / "course-hunter", SKILL, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    (WORLD / "data").mkdir(parents=True, exist_ok=True)
    AGENT.mkdir(parents=True, exist_ok=True)
    for name in ("registration.py", "simulator.py", "data/initial_state.json", "data/scenario.json"):
        shutil.copy(ROOT / "registration_system" / name, WORLD / name)
    for name in ("AGENT.md", "request.json"):
        shutil.copy(ROOT / "agent" / name, AGENT / name)
    (AGENT / "config.json").write_text(json.dumps({
        "registration_script": "../registration_system/registration.py", "data_dir": None,
        "screen_note": "הדגמה, נתונים סינתטיים"}, ensure_ascii=False, indent=2), encoding="utf-8")
    (DEMO / "CLAUDE.md").write_text(INSTRUCTIONS, encoding="utf-8")

    data = WORLD / "data"
    state = simulator.new_state(data, date.today() - timedelta(days=2))
    state["auto_advance"] = False  # only this script moves the demo's days
    simulator.save_state(data, state)
    for _ in range(2):
        daily()
        simulator.advance_one_day(state := simulator.load_current_state(data), simulator.load_scenario(data))
        simulator.save_state(data, state)


def main():
    if sys.argv[1:] not in ([], ["run"], ["--no-screen"], ["run", "--no-screen"]):
        sys.exit(__doc__)
    if "run" in sys.argv:
        daily()
        print("Third morning done. Look at the dashboard.")
    else:
        prepare()
        print("The demo is ready: two mornings have passed, the third is waiting.")
    if "--no-screen" not in sys.argv:
        os.startfile(AGENT / "dashboard.html")


if __name__ == "__main__":
    main()
