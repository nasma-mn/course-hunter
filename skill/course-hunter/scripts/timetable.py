"""The weekly timetable that follows from the registration, and how to show it in CheeseFork.

CheeseFork (https://cheesefork.cf) lists the real courses of one university, so our mock courses are
shown there as personal events. Without an account the site keeps them only in the browser.
"""

import json

from rules import DAYS, valid_constraint

FIRST_EVENT_ID = 9000000001  # far from the ids the site gives (unix seconds), so we only ever touch our own

# Replaces the events we put there before and leaves the student's own events alone.
PLACE_EVENTS = """await (async () => {
  if (location.hostname !== 'cheesefork.cf') return {error: 'open https://cheesefork.cf/ first'};
  const user = await new Promise(done => firebase.auth().onAuthStateChanged(done));
  if (user) return {error: 'someone is signed in to CheeseFork; nothing was changed'};
  const semester = new URLSearchParams(location.search).get('semester') || localStorage.getItem('lastSelectedSemester');
  if (!semester) return {error: 'no semester is selected; nothing was changed'};
  const events = EVENTS;
  const key = semester + '_custom_events';
  const saved = JSON.parse(localStorage.getItem(key) || '{}');
  for (const id of Object.keys(saved)) if (/^90000000\\d\\d$/.test(id)) delete saved[id];
  const others = Object.keys(saved).length;
  localStorage.setItem(key, JSON.stringify(Object.assign(saved, events)));
  return {placed: Object.keys(events).length, left_alone: others, semester};
})()"""


def lessons(registration, course):
    """The lecture and the group of the registered course, or [] when it is not part of this course data."""
    group = next((g for g in course["groups"].values() if registration
                  and (g["course"], g["group"]) == (registration["course"], registration["group"])), None)
    if not group:
        return []
    title = f"{group.get('course_name') or course['name']} ({group['course']})"
    lecture = group["lecture"] if "lecture" in group else course["lecture"]
    if not lecture:
        return [item(title, f"קבוצה {group['group']}", group)]
    return [item(title, "הרצאה", lecture), item(title, f"תרגול, קבוצה {group['group']}", group)]


def item(title, kind, record):
    return {"title": title, "kind": kind, "day": record["day"], "start": record["start"], "end": record["end"]}


def week(registration, course, request):
    """Lessons plus the student's fixed commitments, in the order of the week."""
    busy = [item(c.get("label") or "אילוץ", "אילוץ", c) for c in request.get("hard_constraints") or []
            if valid_constraint(c)]
    return sorted(lessons(registration, course) + busy, key=lambda i: (DAYS.index(i["day"]), i["start"]))


def cheesefork_script(items):
    """JavaScript to run on the CheeseFork page. Its calendar week starts on Sunday 2017-01-01."""
    events = {}
    for number, i in enumerate(items):
        date = f"2017-01-{DAYS.index(i['day']) + 1:02}"
        events[str(FIRST_EVENT_ID + number)] = {
            "title": f"{i['title']}\n{i['kind']}\n{i['start']}-{i['end']}",
            "start": f"{date}T{i['start']}:00", "end": f"{date}T{i['end']}:00"}
    return PLACE_EVENTS.replace("EVENTS", json.dumps(events, ensure_ascii=False))
