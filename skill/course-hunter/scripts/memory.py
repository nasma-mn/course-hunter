"""Read and write MEMORY.md: a page people can read, with the exact data in a JSON block."""

import json
import os
import re
import time

from rules import group_label

STATUS_LABELS = {
    "searching": "מחפשת מקום",
    "awaiting_answer": "רשומה, הסוכן ממתין לתשובה",
    "registered_searching": "רשומה, הסוכן ממשיך לחפש את הקבוצה המועדפת",
    "paused": "מושהית עד לתשובה",
    "done": "הסתיימה",
}
JSON_BLOCK = re.compile(r"```json\n(.*?)\n```", re.S)


def new_memory():
    return {
        "status": "searching",
        "outcome": None,
        "registration": None,
        "course_found": None,      # the course number we found from a name
        "daily": None,             # what the last daily summary saw: date, seats, registration
        "previous_daily": None,    # the summary before it, for "what changed"
        "last_check": None,
        "days_without_match": 0,
        "days_system_down": 0,
        "last_down_date": None,
        "questions": [],
        "draft": {"status": "none", "text": None},
        "rejected_groups": [],
        "events": [],
        "notes": [],
        "next_step": "",
    }


def load(home):
    """Return (memory, history_was_lost)."""
    path = home / "MEMORY.md"
    if not path.exists():
        return new_memory(), False
    match = JSON_BLOCK.search(path.read_text(encoding="utf-8"))
    try:
        data = json.loads(match.group(1))
        return {**new_memory(), **data}, False
    except (AttributeError, TypeError, json.JSONDecodeError):
        os.replace(path, home / "MEMORY.damaged.md")
        return new_memory(), True


def open_questions(memory):
    return [q for q in memory["questions"] if q["status"] == "open"]


def registration_text(registration):
    if not registration:
        return "לא רשומה"
    return f"רשומה ל{group_label(registration)} ({registration['slot']})"


def render(memory):
    events = [f"- {e['date']} {e['time']}: {e['text']}" for e in memory["events"][-15:]]
    questions = [f"- {q['id']}: {q['text']} (נשאלה ב-{q['asked_on']}, תזכורות: {q['reminders']} מתוך 3)"
                 for q in open_questions(memory)]
    notes = [f"- {note}" for note in memory["notes"]]
    lines = [
        "# MEMORY: צייד הקורסים", "",
        "הקובץ נכתב על ידי הסוכן בסוף כל ריצה, ונקרא בתחילת הריצה הבאה. לא עורכים אותו ידנית.", "",
        "## איפה אנחנו עומדים", "",
        f"- מצב המשימה: {STATUS_LABELS[memory['status']]}",
        f"- רישום: {registration_text(memory['registration'])}",
        f"- ימים רצופים בלי מקום מתאים: {memory['days_without_match']}",
        f"- סיכום יומי אחרון: {memory['daily']['date'] if memory['daily'] else 'עדיין לא היה'}", "",
        "## מה נעשה", "", *(events or ["- עדיין כלום"]), "",
        "## מה פתוח", "", *(questions or ["- אין שאלות פתוחות"]), "",
        "## מה למדתי", "", *(notes or ["- עדיין כלום"]), "",
        "## הצעד הבא", "", memory["next_step"] or "ריצה ראשונה", "",
        "## נתונים לסוכן", "",
        "```json", json.dumps(memory, ensure_ascii=False, indent=1), "```", "",
    ]
    return "\n".join(lines)


def write_atomic(path, text):
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8", newline="\n")
    for attempt in range(5):
        try:
            os.replace(temp, path)
            return
        except PermissionError:  # Windows: someone has the file open for a moment
            if attempt == 4:
                raise
            time.sleep(0.2)


def save(home, memory):
    write_atomic(home / "MEMORY.md", render(memory))
