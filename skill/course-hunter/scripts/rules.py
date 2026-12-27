"""Fixed rules: is the request usable, and does a practice group fit it?"""

import re

DAYS = ("ראשון", "שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת")
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def is_time(value):
    return isinstance(value, str) and TIME.fullmatch(value) is not None


def group_label(record):
    """Groups found through a category also carry the name of their course."""
    course = record.get("course_name")
    return f"קבוצה {record['group']}" + (f" של \"{course}\"" if course else "")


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
    if item.get("type") == "course":
        return bool(item.get("name"))
    return item.get("type") == "avoid_day" and item.get("day") in DAYS


def same_course_name(asked, actual):
    """Students shorten names: "למידת מכונה" is "מבוא ללמידת מכונה", but not "מבני נתונים".

    Every word asked for must appear in the real name, allowing one or two attached prefix letters.
    Also used for categories, so "קורסי ספורט" is "ספורט".
    """
    words = [word for word in asked.split() if word not in ("קורס", "קורסי", "קורסים")]

    def appears(word):
        return any(real.endswith(word) and len(real) - len(word) <= 2
                   and set(real[:len(real) - len(word)]) <= set("והבכלמש") for real in actual.split())
    return bool(words) and all(appears(word) for word in words)


def find_by_name(asked, records):
    """Records whose name fits. An exact name wins over longer names that contain it."""
    exact = [r for r in records if r["name"] == asked.strip()]
    return exact or [r for r in records if same_course_name(asked, r["name"])]


def constraint_question(item):
    name = item.get("label") or "ללא שם"
    if item.get("day") in DAYS:
        return f"באילו שעות ביום {item['day']} האילוץ \"{name}\"?"
    if is_time(item.get("start")) and is_time(item.get("end")):
        return f"באיזה יום האילוץ \"{name}\"?"
    return f"באיזה יום ובאילו שעות האילוץ \"{name}\"?"


def preference_label(item):
    return {"not_before": f"לא להתחיל לפני {item.get('time')}",
            "not_after": f"לא לסיים אחרי {item.get('time')}",
            "avoid_day": f"לא ללמוד ביום {item.get('day')}",
            "course": f"עדיף {item.get('name')}"}[item["type"]]


def breaks_preference(group, item):
    if item["type"] == "not_before":
        return group["start"] < item["time"]
    if item["type"] == "not_after":
        return group["end"] > item["time"]
    if item["type"] == "course":  # matters only inside a category
        return "course_name" in group and not same_course_name(item["name"], group["course_name"])
    return group["day"] == item["day"]


def classify(group, request):
    """Return (fit, reasons); fit is "conflict", "partial" or "match"."""
    clashes = [f"מתנגשת עם {c.get('label') or 'אילוץ'} ({slot(c)})"
               for c in request.get("hard_constraints") or []
               if valid_constraint(c) and any(overlaps(hours, c) for hours in (group, group.get("lecture")) if hours)]
    if clashes:
        return "conflict", clashes
    broken = [f"לא עומדת בהעדפה \"{preference_label(p)}\""
              for p in request.get("preferences") or []
              if valid_preference(p) and breaks_preference(group, p)]
    return ("partial", broken) if broken else ("match", [])


def undecided_constraint(group, request):
    """A constraint with missing details that may still clash with this group, or None."""
    return next((c for c in request.get("hard_constraints") or []
                 if not valid_constraint(c) and (c.get("day") not in DAYS or c["day"] == group["day"])), None)


def request_issues(request, course=None):
    """Problems the student must settle.

    blocks: "check" = do not even look, "register" = look but do not register, None = just ask.
    """
    issues = []

    def add(key, text, blocks):
        issues.append({"key": key, "text": text, "blocks": blocks})

    if not any(request.get(field) for field in ("course_id", "course_name", "category")):
        add("course_id", "לאיזה קורס להירשם? אפשר לתת מספר, שם, או קטגוריה כמו קורסי ספורט.", "check")

    for number, text in enumerate(request.get("unclear") or [], 1):
        add(f"unclear-{number}", text, "register")

    constraints = request.get("hard_constraints")
    if constraints is None:
        add("constraints", "אילו שעות תפוסות אצלך? אם אין אילוצים, אפשר לענות \"אין\".", "register")
    for item in constraints or []:
        if not valid_constraint(item):
            add(f"constraint-{item.get('label') or 'ללא שם'}", constraint_question(item), "register")
    for item in request.get("preferences") or []:
        if not valid_preference(item):
            name = item.get("label") or "ללא שם"
            add(f"preference-{name}", f"ההעדפה \"{name}\" לא ברורה. אפשר לנסח אותה שוב?", "register")

    if course is None:
        return issues

    name = (request.get("course_name") or "").strip()
    if name and request.get("course_id") and not same_course_name(name, course["name"]):
        add("course_name", f"ביקשת \"{name}\", אבל קורס {course['id']} הוא \"{course['name']}\". "
                           "לאיזה קורס הכוונה?", "register")
    if constraints and course["lecture"] and classify(course["lecture"], {**request, "preferences": []})[0] == "conflict":
        add("lecture", f"ההרצאה עצמה ({slot(course['lecture'])}) מתנגשת עם אילוץ שלך. איך להמשיך?",
            "register")

    preferred = request.get("preferred_group")
    if preferred and preferred not in course["groups"]:
        add("preferred", f"קבוצה {preferred} לא קיימת בקורס. מה הקבוצה המועדפת?", None)
    elif preferred and classify(course["groups"][preferred], request)[0] == "conflict":
        add("preferred", f"הקבוצה המועדפת {preferred} מתנגשת עם אילוץ שלך, ולכן לא אירשם אליה. "
                         "מה הקבוצה המועדפת?", None)
    return issues
