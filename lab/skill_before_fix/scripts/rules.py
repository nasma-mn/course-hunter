"""Fixed rules: is the request usable, and does a practice group fit it?"""

import re

DAYS = ("ראשון", "שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת")
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def is_time(value):
    return isinstance(value, str) and TIME.fullmatch(value) is not None


def slot(record):
    return f"{record['day']} {record['start']}-{record['end']}"


def overlaps(a, b):
    """Touching ends (one stops at 14:00, the other starts at 14:00) do not overlap."""
    return a["day"] == b["day"] and a["start"] < b["end"] and b["start"] < a["end"]


def valid_constraint(item):
    return (item.get("day") in DAYS and is_time(item.get("start")) and is_time(item.get("end"))
            and item["start"] < item["end"])


def valid_preference(item):
    if item.get("type") in ("not_before", "not_after"):
        return is_time(item.get("time"))
    return item.get("type") == "avoid_day" and item.get("day") in DAYS


def preference_label(item):
    return {"not_before": f"לא להתחיל לפני {item.get('time')}",
            "not_after": f"לא לסיים אחרי {item.get('time')}",
            "avoid_day": f"לא ללמוד ביום {item.get('day')}"}[item["type"]]


def breaks_preference(group, item):
    if item["type"] == "not_before":
        return group["start"] < item["time"]
    if item["type"] == "not_after":
        return group["end"] > item["time"]
    return group["day"] == item["day"]


def classify(group, request):
    """Return (fit, reasons); fit is "conflict", "partial" or "match"."""
    clashes = [f"מתנגשת עם {c.get('label') or 'אילוץ'} ({slot(c)})"
               for c in request.get("hard_constraints") or []
               if valid_constraint(c) and overlaps(group, c)]
    if clashes:
        return "conflict", clashes
    broken = [f"לא עומדת בהעדפה: {preference_label(p)}"
              for p in request.get("preferences") or []
              if valid_preference(p) and breaks_preference(group, p)]
    return ("partial", broken) if broken else ("match", [])


def request_issues(request, course=None):
    """Problems the student must settle.

    blocks: "check" = do not even look, "register" = look but do not register, None = just ask.
    """
    issues = []

    def add(key, text, blocks):
        issues.append({"key": key, "text": text, "blocks": blocks})

    if not request.get("course_id"):
        add("course_id", "לאיזה קורס להירשם? חסר מספר קורס.", "check")

    for number, text in enumerate(request.get("unclear") or [], 1):
        add(f"unclear-{number}", text, "register")

    constraints = request.get("hard_constraints")
    if constraints is None:
        add("constraints", "אילו שעות תפוסות אצלך? אם אין אילוצים, אפשר לענות \"אין\".", "register")
    for item in constraints or []:
        if not valid_constraint(item):
            name = item.get("label") or "ללא שם"
            add(f"constraint-{name}", f"באיזה יום ובאילו שעות האילוץ \"{name}\"?", "register")
    for item in request.get("preferences") or []:
        if not valid_preference(item):
            name = item.get("label") or "ללא שם"
            add(f"preference-{name}", f"ההעדפה \"{name}\" לא ברורה. אפשר לנסח אותה שוב?", "register")

    if course is None:
        return issues

    name = (request.get("course_name") or "").strip()
    if name and name != course["name"]:
        add("course_name", f"ביקשת \"{name}\", אבל קורס {course['id']} הוא \"{course['name']}\". "
                           "לאיזה קורס הכוונה?", "register")
    if constraints and classify(course["lecture"], {**request, "preferences": []})[0] == "conflict":
        add("lecture", f"ההרצאה עצמה ({slot(course['lecture'])}) מתנגשת עם אילוץ שלך. איך להמשיך?",
            "register")

    preferred = request.get("preferred_group")
    if preferred and preferred not in course["groups"]:
        add("preferred", f"קבוצה {preferred} לא קיימת בקורס. מה הקבוצה המועדפת?", None)
    elif preferred and classify(course["groups"][preferred], request)[0] == "conflict":
        add("preferred", f"הקבוצה המועדפת {preferred} מתנגשת עם אילוץ שלך, ולכן לא אירשם אליה. "
                         "מה הקבוצה המועדפת?", None)
    return issues
