"""The once-a-day Hebrew summary. Registration changes come first."""

from memory import STATUS_LABELS, open_questions, registration_text, write_atomic
from rules import classify, group_label, slot, undecided_constraint
from timetable import lessons, week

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
    units = [("הרצאה", "lecture", course["lecture"])] if course["lecture"] else []
    units += [(group_label(group) + (f" ({key})" if "course_name" in group else ""), key, group)
              for key, group in course["groups"].items()]
    lines = ["## מקומות פנויים", "", "| | מתי | בסוף הריצה הקודמת | בתחילת הריצה הזו | התאמה |", "|---|---|---|---|---|"]
    for label, key, record in units:
        fit = ""
        if key != "lecture":
            kind, reasons = classify(record, request)
            fit = FIT_LABELS[kind] + (f": {'; '.join(reasons)}" if reasons else "")
            missing = undecided_constraint(record, request)
            if missing and kind != "conflict":
                fit = f"עוד לא ידוע: חסרים פרטים על {missing.get('label') or 'אילוץ'}"
            if key == request.get("preferred_group"):
                fit += " (המועדפת)"
        before = previous.get(key, "-")
        now = f"**{record['free']}**" if before != "-" and before != record["free"] else record["free"]
        lines.append(f"| {label} | {slot(record)} | {before} | {now} | {fit} |")
    return lines + [""]


def timetable_section(memory, course, request):
    """The student's week, once there is a registration to show."""
    if course is None or not lessons(memory["registration"], course):
        return []
    lines = ["## הלוז השבועי", "", "| יום | שעות | מה |", "|---|---|---|"]
    lines += [f"| {i['day']} | {i['start']}-{i['end']} | {i['title']}: {i['kind']} |"
              for i in week(memory["registration"], course, request)]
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


def what_i_did(memory, date, course, other):
    # Things that happened after the previous summary, on an earlier day, carry their date.
    lines = [f"- {e['text']}" if e["date"] == date else f"- {e['date']}: {e['text']}" for e in other]
    if not lines and events_for(memory, date):
        return []  # everything that happened is already listed under registration changes
    if not lines:
        lines = ["- בדקתי את הקורס. לא נדרשה פעולה." if course else "- לא בדקתי מקומות."]
    return ["## מה עשיתי", "", *lines, ""]


def render(memory, date, course, request):
    other = [e for e in events_for(memory, date) if not e["registration"]]
    checked_on, _, checked_at = (memory["last_check"] or "").partition(" ")
    as_of = f" (נכון לשעה {checked_at})" if checked_on == date else ""
    lines = [f"# סיכום יומי: {date}", "", f"מצב המשימה: **{STATUS_LABELS[memory['status']]}**{as_of}", ""]
    lines += registration_section(memory, date)
    lines += what_i_did(memory, date, course, other) + seats_section(memory, date, course, request)
    lines += timetable_section(memory, course, request)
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
