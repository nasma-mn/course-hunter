"""The once-a-day Hebrew summary. Registration changes come first."""

from memory import STATUS_LABELS, open_questions, registration_text, write_atomic
from rules import classify, slot

FIT_LABELS = {"conflict": "לא מתאימה", "partial": "מתאימה חלקית", "match": "מתאימה"}


def events_for(memory, date):
    """Events not yet reported, or already reported in this same day's summary."""
    return [e for e in memory["events"] if e["reported_on"] in (None, date)]


def last_summary_before(memory, date):
    """The daily summary to compare with, also on a day the system could not be read."""
    daily = memory["daily"]
    return memory["previous_daily"] if daily and daily["date"] == date else daily


def registration_section(memory, date):
    previous = last_summary_before(memory, date)
    before = registration_text(previous["registration"]) if previous else "אין סיכום קודם"
    now = registration_text(memory["registration"])
    changes = [e for e in events_for(memory, date) if e["registration"]]

    lines = ["## שינויים ברישום", "", "| בסיכום הקודם | עכשיו |", "|---|---|", f"| {before} | {now} |", ""]
    if changes:
        lines += ["**מה קרה בדרך**", ""] + [f"- {e['date']} {e['time']}: {e['text']}" for e in changes]
    elif previous:
        lines.append("אין שינוי ברישום מאז הסיכום הקודם.")
    else:
        lines.append("זה הסיכום הראשון. מכאן אשווה בכל יום ליום שלפניו.")
    return lines + [""]


def seats_section(memory, date, course, request):
    if course is None:
        return ["## מקומות פנויים", "", "אין היום מידע ממערכת הרישום.", ""]
    previous = (last_summary_before(memory, date) or {}).get("seats") or {}
    units = [("הרצאה", "lecture", course["lecture"])]
    units += [(f"קבוצה {gid}", gid, group) for gid, group in course["groups"].items()]
    lines = ["## מקומות פנויים", "", "| | מתי | בסיכום הקודם | היום | התאמה |", "|---|---|---|---|---|"]
    for label, key, record in units:
        fit = ""
        if key != "lecture":
            kind, reasons = classify(record, request)
            fit = FIT_LABELS[kind] + (f": {'; '.join(reasons)}" if reasons else "")
            if key == request.get("preferred_group"):
                fit += " (המועדפת)"
        before = previous.get(key, "-")
        now = f"**{record['free']}**" if before != "-" and before != record["free"] else record["free"]
        lines.append(f"| {label} | {slot(record)} | {before} | {now} | {fit} |")
    return lines + [""]


def questions_section(memory):
    lines = ["## מה צריך ממך", ""]
    waiting = open_questions(memory)
    if not waiting:
        return lines + ["כלום. אין שאלות פתוחות.", ""]
    for question in waiting:
        reminder = f" (תזכורת {question['reminders']} מתוך 3)" if question["reminders"] else ""
        lines.append(f"**{question['id']}. {question['text']}**{reminder}")
        lines.append("")
        lines += [f"{n}. {option['label']}" for n, option in enumerate(question["options"], 1)]
        lines.append("")
    return lines


def render(memory, date, course, request):
    other = [e for e in events_for(memory, date) if not e["registration"]]
    lines = [f"# סיכום יומי: {date}", "", f"מצב המשימה: **{STATUS_LABELS[memory['status']]}**", ""]
    lines += registration_section(memory, date)
    lines += ["## מה עשיתי", ""]
    lines += [f"- {e['text']}" for e in other] or ["- בדקתי את הקורס. לא נדרשה פעולה נוספת."]
    lines += [""] + seats_section(memory, date, course, request)
    if memory["draft"]["status"] == "ready":
        lines += ["## טיוטת פנייה למזכירות (לא נשלחה)", ""]
        lines += [f"> {line}" if line else ">" for line in memory["draft"]["text"].splitlines()] + [""]
    lines += questions_section(memory)
    lines += ["## הצעד הבא", "", memory["next_step"], ""]
    return "\n".join(lines)


def write(home, memory, date, course, request):
    """Write the summary for this date (replacing an earlier one) and mark its events as reported."""
    folder = home / "reports"
    folder.mkdir(exist_ok=True)
    path = folder / f"{date}.md"
    write_atomic(path, render(memory, date, course, request))
    for event in memory["events"]:
        event["reported_on"] = event["reported_on"] or date
    return path
