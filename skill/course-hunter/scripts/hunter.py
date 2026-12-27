"""Course Hunter engine: every step of the SOP that needs no judgement.

    python hunter.py --home AGENT_DIR check                quick check: register at once if a seat fits
    python hunter.py --home AGENT_DIR watch --every 300    repeat the quick check until the task ends
    python hunter.py --home AGENT_DIR daily                full daily run, writes the daily summary
    python hunter.py --home AGENT_DIR answer Q1 stop       apply the student's answer to a question
    python hunter.py --home AGENT_DIR switch 03            the student asked to move to another group
                                                           (in a category: COURSE/GROUP, like 30102/02)
    python hunter.py --home AGENT_DIR stop                 the student asked to end the task
    python hunter.py --home AGENT_DIR note "..."           remember something for the next runs
    python hunter.py --home AGENT_DIR status               show open questions and current state
    python hunter.py --home AGENT_DIR timetable            the weekly timetable, and a script that shows it
                                                           in CheeseFork; changes nothing

AGENT_DIR holds config.json, request.json, MEMORY.md, dashboard.html, reports/ and outbox/.
Every command that changes the memory also redraws dashboard.html.
Prints JSON. Exit codes: 0 ok, 1 bad input, 5 another run is in progress.
"""

import argparse
import copy
import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

import memory as store
import report
import timetable
from rules import classify, find_by_name, group_label, request_issues, slot

MAX_REMINDERS = 3
DAYS_BEFORE_DRAFT = 2
STALE_LOCK_SECONDS = 600


class BadInput(Exception):
    pass


class Busy(Exception):
    pass


class RegistrationSystem:
    """The only door to the registration system."""

    def __init__(self, script, data_dir=None):
        self.command = [sys.executable, "-B", str(script)]
        if data_dir:
            self.command += ["--data-dir", str(data_dir)]

    def call(self, *args):
        """Return (exit_code, data). Any failure to get an answer counts as 3, unavailable."""
        try:
            done = subprocess.run([*self.command, *args], capture_output=True, encoding="utf-8", timeout=30)
            return done.returncode, json.loads(done.stdout)
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            return 3, {"error": "no answer from the registration system"}

    def read(self, *args):
        """A call that changes nothing, so it is safe to try twice."""
        code, data = self.call(*args)
        return self.call(*args) if code == 3 else (code, data)


class Hunt:
    def __init__(self, home, request, memory, system, now=None):
        self.home, self.request, self.memory, self.system = home, request, memory, system
        self.now = now or datetime.now()
        self.today = None     # the registration system's date once we have read it
        self.course = None    # what this run saw, before acting on it
        self.course_id = request.get("course_id")  # or found by name on the first look
        self.not_found = None  # the question to ask when nothing fits what the student wrote
        self.actions = []

    # ---- small helpers -------------------------------------------------

    def event(self, text, registration=False):
        """Log something that happened. registration=True puts it in the change summary."""
        self.memory["events"].append({
            "date": self.today, "time": self.now.strftime("%H:%M"), "text": text,
            "registration": registration, "reported_on": None})
        self.actions.append(text)

    def ask(self, kind, text, options, key=None):
        """Open a question, unless the same one is open. Seats can come and go all day,
        so a question about a seat is also not repeated on the same day."""
        for old in self.memory["questions"]:
            if (old["kind"], old["key"]) == (kind, key) and (
                    old["status"] == "open"
                    or (kind in ("approve_group", "switch") and old["asked_on"] == self.today)):
                return
        self.memory["questions"].append({
            "id": f"Q{len(self.memory['questions']) + 1}", "kind": kind, "key": key, "text": text,
            "options": [{"choice": c, "label": label} for c, label in options],
            "asked_on": self.today, "reminders": 0, "last_reminded": None,
            "status": "open", "answer": None})

    def close(self, *kinds, keep_keys=None):
        """Close open questions of these kinds, except those whose key is in keep_keys."""
        closed = []
        for question in store.open_questions(self.memory):
            if question["kind"] in kinds and question["key"] not in (keep_keys or ()):
                question["status"] = "closed"
                closed.append(question)
        return closed

    def finish(self, outcome, text):
        self.memory["status"], self.memory["outcome"] = "done", outcome
        for question in store.open_questions(self.memory):
            question["status"] = "closed"
        if self.memory["draft"]["status"] == "ready":
            self.memory["draft"]["status"] = "cancelled"
        self.event(text)

    def preferred(self):
        group = self.request.get("preferred_group")
        if self.course and group in self.course["groups"]:
            if classify(self.course["groups"][group], self.request)[0] != "conflict":
                return group
        return None

    def label(self, key):
        """How to name a group to the student."""
        group = self.course["groups"].get(key) if self.course else None
        return group_label(group or {"group": key})

    def key_of(self, registration):
        """The key of the registered group, or None if it is not part of what we are looking for."""
        groups = self.course["groups"] if self.course and registration else {}
        return next((key for key, group in groups.items()
                     if (group["course"], group["group"]) == (registration["course"], registration["group"])), None)

    # ---- reading the system ---------------------------------------------

    def look(self):
        """Read what the student asked for: one course, by number or name, or a whole category.

        Return (exit_code, data). data["course"]["groups"] holds every group to consider,
        keyed "04" in one course and "30102/02" in a category.
        """
        if not self.course_id:
            code, data = self.system.read("courses")
            if code != 0:
                return code, data
            name, category = self.request.get("course_name"), self.request.get("category")
            if not name:
                return self.look_at_category(category, data)
            found = find_by_name(name, data["courses"])
            if len(found) != 1:
                options = ", ".join(f"{c['name']} ({c['id']})" for c in found)
                self.not_found = (f"יש כמה קורסים שמתאימים לשם \"{name}\": {options}. לאיזה מהם הכוונה?" if found
                                  else f"לא מצאתי קורס בשם \"{name}\". מה השם המלא או המספר שלו?")
                return 2, data
            self.course_id = found[0]["id"]
        code, data = self.system.read("course", self.course_id)
        if code == 0:
            for key, group in data["course"]["groups"].items():
                group.update(course=self.course_id, group=key)
        elif code == 2:
            self.not_found = f"קורס {self.course_id} לא קיים במערכת. מה השם או המספר הנכון?"
        return code, data

    def look_at_category(self, asked, data):
        names = sorted({c["category"] for c in data["courses"] if c.get("category")})
        found = find_by_name(asked or "", [{"name": name} for name in names])
        if len(found) != 1:
            self.not_found = f"לא מצאתי קטגוריה בשם \"{asked}\". הקטגוריות במערכת: {', '.join(names)}. לאיזו הכוונה?"
            return 2, data
        category = found[0]["name"]
        code, data = self.system.read("category", category)
        if code != 0:
            return code, data
        groups = {}
        for course in data["courses"]:
            lecture = course["lecture"]
            for group_id, group in course["groups"].items():
                free = min(group["free"], lecture["free"]) if lecture else group["free"]
                groups[f"{course['id']}/{group_id}"] = {**group, "free": free, "lecture": lecture, "group": group_id,
                                                        "course": course["id"], "course_name": course["name"]}
        return 0, {**data, "course": {"id": None, "name": category, "category_search": True,
                                      "lecture": None, "groups": groups}}

    def observe(self):
        """Read what the student asked for. Return "ok", "down", "missing" or "closed"."""
        code, data = self.look()
        if code == 3:
            last = self.memory["daily"]["date"] if self.memory["daily"] else ""
            self.today = max(self.now.date().isoformat(), last)
            return "down"
        self.today = data["system_date"]
        if code != 0:
            return "missing"
        self.course = data["course"]
        if self.course_id != self.request.get("course_id") and self.memory["course_found"] != self.course_id:
            self.memory["course_found"] = self.course_id
            self.event(f"לפי השם \"{self.request['course_name']}\" מצאתי את קורס {self.course_id}, "
                       f"\"{self.course['name']}\".")
        self.reconcile(data["my_registration"])
        until = self.request.get("search_until")
        if not data["registration_open"] or (until and self.today > until):
            return "closed"
        return "ok"

    def reconcile(self, actual):
        """The system is right. If it disagrees with memory, fix memory and report the gap."""
        known = self.memory["registration"]
        same = (known and actual and (known["course"], known["group"]) == (actual["course"], actual["group"]))
        if same or (not known and not actual):
            return
        if actual and not self.key_of(actual):
            self.memory["registration"] = {**actual, "slot": f"קורס {actual['course']}"}
            self.memory["status"] = "paused"
            self.event(f"יש במערכת רישום לקורס אחר ({actual['course']}), שלא אני ביצעתי.", registration=True)
            self.ask("resume", "יש רישום לקורס אחר. להמשיך לחפש מקום בקורס שביקשת?", RESUME_OPTIONS)
        elif actual:
            self.memory["registration"] = self.describe(actual)
            self.event(f"במערכת מופיע רישום ל{self.label(self.key_of(actual))} שלא היה בזיכרון שלי. עדכנתי את הזיכרון.",
                       registration=True)
            if self.memory["status"] != "registered_searching":
                self.memory["status"] = "awaiting_answer"
                self.ask_about_registration()
        else:
            self.memory["registration"] = None
            self.memory["status"] = "paused"
            self.close("registered", "switch")
            self.event(f"הרישום ל{group_label(known)} כבר לא מופיע במערכת, ולא אני ביטלתי אותו.",
                       registration=True)
            self.ask("resume", "הרישום שלך כבר לא מופיע במערכת. להמשיך לחפש מקום?", RESUME_OPTIONS)

    def describe(self, registration):
        group = self.course["groups"][self.key_of(registration)]
        extra = {"course_name": group["course_name"]} if "course_name" in group else {}
        return {**registration, **extra, "slot": slot(group)}

    # ---- registering ------------------------------------------------------

    def try_to_register(self, group_id):
        """Return "registered", "taken" or "unsure"."""
        group, label = self.course["groups"][group_id], self.label(group_id)
        code, data = self.system.call("register", group["course"], group["group"])
        if code in (2, 4):
            self.event(f"נמצא מקום ב{label} וניסיתי להירשם, אבל ההרשמה נדחתה "
                       f"({refusal(data)}). אנסה שוב כשיתפנה מקום.", registration=True)
            return "taken"
        check_code, check = self.look()
        actual = check.get("my_registration") if check_code == 0 else None
        if self.key_of(actual) != group_id:
            self.memory["status"] = "paused"
            self.event(f"ניסיתי להירשם ל{label}, אבל לא הצלחתי לוודא שהרישום נקלט. לא אנסה שוב לבד.",
                       registration=True)
            self.ask("resume", f"לא בטוח שההרשמה ל{label} נקלטה. בדקי במערכת. להמשיך לחפש?",
                     RESUME_OPTIONS)
            return "unsure"
        self.memory["registration"] = self.describe(actual)
        self.memory["status"] = "awaiting_answer"
        self.memory["days_without_match"] = 0
        self.close("approve_group", "send_draft")
        self.event(f"נמצא מקום ב{label} ({slot(group)}), ונרשמתי אליה.", registration=True)
        if self.memory["draft"]["status"] == "ready":
            self.memory["draft"]["status"] = "cancelled"
            self.event("ביטלתי את טיוטת הפנייה למזכירות, כי נמצא מקום. היא לא נשלחה.")
        self.ask_about_registration()
        return "registered"

    def ask_about_registration(self):
        """Ask what to do with the registration. If already asked, refresh the choices:
        the student may have changed the request since, for example dropped a constraint."""
        registration, preferred = self.memory["registration"], self.preferred()
        current = self.key_of(registration)
        if not current:
            return  # the request is now about something else; the question about this seat stays as it was
        options = [("stop", "להשאיר ולהפסיק לחפש")]
        if preferred and preferred != current:
            options.append(("search", f"להשאיר ולהמשיך לחפש את {self.label(preferred)}"))
        options.append(("cancel", "לבטל את הרישום"))
        text = (f"נרשמת ל\"{registration.get('course_name') or self.course['name']}\", קבוצה {registration['group']}, "
                f"{registration['slot']}. מה לעשות?")
        for question in store.open_questions(self.memory):
            if question["kind"] == "registered":
                question["text"] = text
                question["options"] = [{"choice": c, "label": label} for c, label in options]
        self.ask("registered", text, options)

    def hunt(self, blocked):
        """Search for a seat. Return True if a fitting seat was found but may not be used yet."""
        lecture_open = not self.course["lecture"] or self.course["lecture"]["free"] > 0
        matches, partial = [], {}
        for group_id, group in self.course["groups"].items():
            if group["free"] < 1 or not lecture_open or group_id in self.memory["rejected_groups"]:
                continue
            fit, reasons = classify(group, self.request)
            if fit == "match":
                matches.append(group_id)
            elif fit == "partial":
                partial[group_id] = reasons
        preferred = self.preferred()
        matches.sort(key=lambda g: (g != preferred, -self.course["groups"][g]["free"], g))

        askable = {}
        if self.request.get("auto_register") is not True:
            askable.update({g: ["אין לי הרשאה מראש להירשם לבד"] for g in matches})
        askable.update(partial)
        for question in self.close("approve_group", keep_keys=askable):
            self.event(f"המקום ב{self.label(question['key'])} נתפס לפני שקיבלתי תשובה. סגרתי את השאלה.")

        if blocked:
            return bool(matches)
        if self.request.get("auto_register") is True:
            for group_id in matches:
                if self.try_to_register(group_id) != "taken":
                    return False
            matches = []
        for group_id, reasons in askable.items():
            if self.course.get("category_search") and any(
                    q["kind"] == "approve_group" for q in store.open_questions(self.memory)):
                break  # a category can have many such groups: ask about one at a time
            self.ask("approve_group", f"יש מקום ב{self.label(group_id)} ({slot(self.course['groups'][group_id])}). "
                                      f"{'; '.join(reasons)}. להירשם?", YES_NO, key=group_id)
        return bool(matches)

    def watch_preferred(self):
        preferred = self.preferred()
        is_free = preferred and self.course["groups"][preferred]["free"] > 0
        if is_free and self.key_of(self.memory["registration"]) != preferred:
            self.ask("switch", f"התפנה מקום בקבוצה המועדפת, {self.label(preferred)} "
                               f"({slot(self.course['groups'][preferred])}). להחליף אליה?", YES_NO, key=preferred)
        elif self.close("switch"):
            self.event("המקום בקבוצה המועדפת נתפס לפני שקיבלתי תשובה. הרישום הקיים נשמר.")

    # ---- one run ------------------------------------------------------------

    def run(self, daily):
        if self.memory["status"] == "done":
            return self.last_report(daily)

        issues = request_issues(self.request)
        if any(issue["blocks"] == "check" for issue in issues):
            self.today = self.now.date().isoformat()
            state = "no_request"
        else:
            state = self.observe()

        first_today = not self.memory["daily"] or self.memory["daily"]["date"] != self.today
        waiting_for_student = False
        if state in ("ok", "closed"):
            self.memory["days_system_down"] = 0
        if state == "ok":
            issues = request_issues(self.request, self.course)
            blocked = any(issue["blocks"] for issue in issues)
            if self.memory["status"] == "searching":
                waiting_for_student = self.hunt(blocked)
            elif self.memory["status"] == "awaiting_answer":
                self.ask_about_registration()
            elif self.memory["status"] == "registered_searching":
                self.watch_preferred()
        elif state == "closed":
            self.end_of_registration()
        elif state == "missing":
            # The text is part of the key, so a second wrong name replaces the first question.
            issues.append({"key": f"missing: {self.not_found}", "blocks": "register", "text": self.not_found})
        elif state == "down" and daily:
            self.count_down_day()

        if state != "down" and self.memory["status"] != "done":
            self.ask_about_request(issues)
        if daily and state == "ok" and first_today and self.memory["status"] == "searching" \
                and not waiting_for_student:
            self.count_day_without_match()

        if daily and state == "ok" and first_today and self.memory["status"] == "registered_searching":
            registration, preferred = self.memory["registration"], self.preferred()
            if preferred and self.course["groups"][preferred]["free"] < 1:
                self.event(f"בדיקה יומית: {self.label(preferred)} עדיין מלאה. "
                           f"הרישום ל{group_label(registration)} בתוקף.")

        self.memory["last_check"] = f"{self.today} {self.now.strftime('%H:%M')}"
        result = {"state": state, "date": self.today}
        if daily:
            self.remind()
            self.memory["next_step"] = self.next_step()
            result["report"] = str(self.write_daily(state, first_today))
        else:
            self.memory["next_step"] = self.next_step()
        return {**result, **self.summary()}

    def last_report(self, daily):
        """After the task ends, one more summary covers what happened since the previous one."""
        if not daily or all(event["reported_on"] for event in self.memory["events"]):
            return {"status": "done", "message": "המשימה הסתיימה. אין מה לבדוק."}
        code, data = self.look()
        self.today = data["system_date"] if code == 0 else self.now.date().isoformat()
        self.course = data.get("course") if code == 0 else None
        first_today = not self.memory["daily"] or self.memory["daily"]["date"] != self.today
        path = self.write_daily("ok" if code == 0 else "down", first_today)
        return {"state": "done", "date": self.today, "report": str(path), **self.summary()}

    def end_of_registration(self):
        registration = self.memory["registration"]
        if self.key_of(registration):
            self.finish("success", f"תקופת הרישום נסגרה. נשארת רשומה ל{group_label(registration)}.")
        else:
            self.finish("failure", "תקופת הרישום נסגרה בלי שהתפנה מקום שאפשר היה להירשם אליו.")

    def ask_about_request(self, issues):
        self.close("request", keep_keys={issue["key"] for issue in issues})
        for issue in issues:
            self.ask("request", issue["text"], [], key=issue["key"])

    def count_day_without_match(self):
        self.memory["days_without_match"] += 1
        days = self.memory["days_without_match"]
        self.event(f"בדיקה יומית: {self.why_not_registered()}. יום {days} ברצף בלי מקום מתאים.")
        if days >= DAYS_BEFORE_DRAFT and self.memory["draft"]["status"] == "none":
            self.memory["draft"] = {"status": "ready", "text": self.draft_text()}
            self.event(f"עברו {days} ימים בלי מקום מתאים, ולכן הכנתי טיוטת פנייה למזכירות. היא לא נשלחה.")
            self.ask("send_draft", "לשלוח את הפנייה למזכירות?", YES_NO)

    def why_not_registered(self):
        parts = []
        for group_id, group in self.course["groups"].items():
            if group["free"] < 1:
                continue
            fit, reasons = classify(group, self.request)
            found = f"יש מקום ב{self.label(group_id)}, אבל "
            if fit == "conflict":
                parts.append(f"{found}היא {' וגם '.join(reasons)}")
            elif self.course["lecture"] and self.course["lecture"]["free"] < 1:
                parts.append(f"{found}ההרצאה מלאה")
            elif group_id in self.memory["rejected_groups"]:
                parts.append(f"{found}ביקשת לא להירשם אליה")
            elif fit == "partial":
                parts.append(f"{found}היא {' וגם '.join(reasons)}, ולכן אני לא נרשם אליה בלי אישור שלך")
        return ". ".join(parts) or "אין מקום פנוי באף קבוצה מתאימה"

    def draft_text(self):
        name = self.request.get("student_name")
        course = (f"לאחד הקורסים בקטגוריה \"{self.course['name']}\"" if self.course.get("category_search")
                  else f"לקורס {self.course['id']}, \"{self.course['name']}\"")
        return (f"שלום רב,\nאני מנסה להירשם {course}, ולא נמצאה קבוצה פנויה שמתאימה למערכת השעות שלי.\n"
                "האם יש רשימת המתנה, או אפשרות להוסיף מקום באחת הקבוצות?\n"
                "תודה" + (f",\n{name}" if name else ""))

    def count_down_day(self):
        if self.memory["last_down_date"] == self.today:
            return
        self.memory["last_down_date"] = self.today
        self.memory["days_system_down"] += 1
        self.event("מערכת הרישום לא הייתה זמינה, גם בניסיון שני. היום לא נספר כיום בלי מקום.")
        if self.memory["days_system_down"] >= 2:
            self.event("המערכת לא זמינה יומיים ברצף. כדאי שתבדקי אותה בעצמך.")

    def remind(self):
        for question in store.open_questions(self.memory):
            is_new = question["asked_on"] == self.today
            if not is_new and question["last_reminded"] != self.today and question["reminders"] < MAX_REMINDERS:
                question["reminders"] += 1
                question["last_reminded"] = self.today

    def write_daily(self, state, first_today):
        if state in ("ok", "closed"):
            _, after = self.look()
            course = after.get("course", self.course)
            if first_today:
                self.memory["previous_daily"] = self.memory["daily"]
            self.memory["daily"] = {
                "date": self.today,
                "seats": {**({"lecture": course["lecture"]["free"]} if course["lecture"] else {}),
                          **{gid: group["free"] for gid, group in course["groups"].items()}},
                "registration": self.memory["registration"]}
        return report.write(self.home, self.memory, self.today, self.course, self.request)

    def next_step(self):
        status = self.memory["status"]
        if status == "done":
            return "המשימה הסתיימה. אין צעד נוסף."
        if status == "paused":
            return "ממתין לתשובה שלך. עד אז אני רק עוקב ולא נרשם."
        if status == "awaiting_answer":
            return "הרישום בתוקף. ממתין שתבחרי מה לעשות איתו."
        if status == "registered_searching":
            return f"הרישום בתוקף. ממשיך לעקוב אחרי {self.label(self.request.get('preferred_group'))}."
        if any(q["kind"] == "request" for q in store.open_questions(self.memory)):
            return "חסר לי פרט בבקשה. אחרי שתעני אמשיך."
        text = "ממשיך לבדוק, ונרשם מיד אם יתפנה מקום מתאים."
        if self.memory["draft"]["status"] == "ready":
            return text + " הפנייה למזכירות ממתינה לאישור שלך."
        if self.memory["draft"]["status"] == "none":
            return text + " אחרי יומיים בלי מקום מתאים אכין פנייה למזכירות."
        return text

    def summary(self):
        return {"status": self.memory["status"], "outcome": self.memory["outcome"],
                "registration": store.registration_text(self.memory["registration"]),
                "actions": self.actions,
                "open_questions": [{k: q[k] for k in ("id", "text", "options", "reminders")}
                                   for q in store.open_questions(self.memory)],
                "next_step": self.memory["next_step"]}

    def timetable(self):
        """The week that follows from the registration as it is in the system right now."""
        code, data = self.look()
        if code == 3:
            raise BadInput("the registration system is unavailable, so there is no timetable to show")
        if code != 0:
            raise BadInput("the course was not found, so there is no timetable to show")
        registration, course = data["my_registration"], data["course"]
        if not timetable.lessons(registration, course):
            raise BadInput("the student is not registered to a course we are looking for, so there are no lessons to show")
        items = timetable.week(registration, course, self.request)
        return {"week": items, "cheesefork_url": "https://cheesefork.cf/",
                "cheesefork_script": timetable.cheesefork_script(items)}

    # ---- the student's answers ------------------------------------------------

    def answer(self, question_id, choice):
        question = next((q for q in store.open_questions(self.memory) if q["id"] == question_id), None)
        if not question:
            raise BadInput(f"no open question {question_id}")
        if question["kind"] == "request":
            raise BadInput("answer this one by updating request.json, then run daily or check")
        if choice not in [option["choice"] for option in question["options"]]:
            raise BadInput(f"choice must be one of {[o['choice'] for o in question['options']]}")
        state = self.observe()
        if question["status"] != "open":
            raise BadInput("the question closed because the registration changed; run status")
        if state == "down":
            raise BadInput("the registration system is unavailable; nothing was changed, try again later")
        question["status"], question["answer"] = "answered", choice
        if state == "closed":
            self.end_of_registration()
        else:
            getattr(self, f"answer_{question['kind']}")(choice, question["key"])
        self.memory["next_step"] = self.next_step()
        return self.summary()

    def answer_registered(self, choice, _key):
        if choice == "stop":
            self.finish("success", "בחרת להשאיר את הרישום ולהפסיק לחפש. המשימה הושלמה.")
        elif choice == "search":
            self.memory["status"] = "registered_searching"
            self.event(f"לפי בחירתך, הרישום נשאר ואני ממשיך לחפש את {self.label(self.preferred())}.")
        else:
            registration = self.memory["registration"]
            code, data = self.system.call("cancel", "--student-asked")
            if code != 0:
                raise BadInput(f"cancel failed: {data.get('error')}")
            self.memory["registration"] = None
            self.memory["rejected_groups"].append(self.key_of(registration) or registration["group"])
            self.memory["status"] = "paused"
            self.event(f"ביטלתי את הרישום ל{group_label(registration)}, לפי בקשתך.", registration=True)
            self.ask("resume", "הרישום בוטל. להמשיך לחפש קבוצה אחרת?", RESUME_OPTIONS)

    def answer_approve_group(self, choice, group_id):
        if not self.course or group_id not in self.course["groups"]:
            raise BadInput("that group is no longer part of the request; run check")
        if choice == "no":
            self.memory["rejected_groups"].append(group_id)
            self.event(f"לא אירשם ל{self.label(group_id)}, לפי בקשתך.")
        else:
            self.try_to_register(group_id)

    def answer_switch(self, choice, group_id):
        if choice == "no":
            self.finish("success", f"בחרת להישאר ב{group_label(self.memory['registration'])}. המשימה הושלמה.")
        else:
            self.switch_to(group_id)

    def switch_to(self, group_id):
        """Move in one step, so there is never a moment without a seat."""
        old, group = group_label(self.memory["registration"]), self.course["groups"][group_id]
        code, data = self.system.call("switch", group["group"], "--course", group["course"], "--student-asked")
        if code != 0:
            self.event(f"ניסיתי להחליף ל{self.label(group_id)}, אבל זה נדחה ({refusal(data)}). "
                       f"נשארת רשומה ל{old}.", registration=True)
            return
        self.memory["registration"] = self.describe(data["my_registration"])
        self.close("registered", "switch")
        self.event(f"החלפתי מ{old} ל{self.label(group_id)}, לפי בקשתך.", registration=True)
        if group_id == self.preferred():
            self.finish("success", "את רשומה לקבוצה המועדפת. המשימה הושלמה.")
        else:
            self.memory["status"] = "awaiting_answer"
            self.ask_about_registration()

    def requested_switch(self, group_id):
        """The student asked on their own to move to another group."""
        state = self.observe()
        if state == "down":
            raise BadInput("the registration system is unavailable; nothing was changed, try again later")
        if state != "ok":
            raise BadInput("registration is closed or the course was not found; nothing was changed")
        current, groups = self.memory["registration"], self.course["groups"]
        if not self.key_of(current):
            raise BadInput("the student is not registered to this course, so there is nothing to switch")
        if group_id not in groups:
            raise BadInput(f"group {group_id} does not exist; groups are {sorted(groups)}")
        if group_id == self.key_of(current):
            raise BadInput(f"the student is already in group {group_id}")
        fit, reasons = classify(groups[group_id], self.request)
        if fit == "conflict":
            raise BadInput(f"group {group_id} clashes: {'; '.join(reasons)}. If the constraint no longer holds, "
                           "update request.json first")
        self.switch_to(group_id)
        self.memory["next_step"] = self.next_step()
        return self.summary()

    def answer_send_draft(self, choice, _key):
        if choice == "no":
            self.memory["draft"]["status"] = "cancelled"
            self.event("לא שלחתי את הפנייה למזכירות, לפי בקשתך.")
            return
        folder = self.home / "outbox"
        folder.mkdir(exist_ok=True)
        store.write_atomic(folder / f"{self.today}-secretary.md", self.memory["draft"]["text"] + "\n")
        self.memory["draft"]["status"] = "sent"
        self.event("הפנייה למזכירות אושרה ונשמרה בתיקיית הדואר היוצא (שליחה מדומה).")

    def answer_resume(self, choice, _key):
        if choice == "no":
            self.finish("stopped", "הפסקתי לחפש, לפי בקשתך.")
        else:
            self.memory["status"] = "searching"
            self.memory["days_without_match"] = 0
            self.event("ממשיך לחפש, לפי בקשתך.")


def refusal(data):
    """Say in Hebrew why the registration system refused."""
    error = data.get("error", "")
    for part, text in (("is full", "המקום כבר נתפס"), ("is closed", "הרישום סגור"),
                       ("already", "כבר קיים רישום"), ("not found", "הקבוצה לא נמצאה")):
        if part in error:
            return text
    return "המערכת לא הסבירה למה"


YES_NO = [("yes", "כן, מאשרת"), ("no", "לא")]
RESUME_OPTIONS = [("yes", "כן, להמשיך לחפש"), ("no", "לא, להפסיק")]


@contextmanager
def lock(home, wait_seconds):
    """Only one run at a time. A lock left behind by a crash expires."""
    path, deadline = home / ".lock", time.monotonic() + wait_seconds
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL))
            break
        except FileExistsError:
            try:
                stale = time.time() - path.stat().st_mtime > STALE_LOCK_SECONDS
            except FileNotFoundError:
                continue
            if stale:
                path.unlink(missing_ok=True)
            elif time.monotonic() > deadline:
                raise Busy("another run is in progress")
            else:
                time.sleep(0.2)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise BadInput(f"missing file: {path.name}")
    except json.JSONDecodeError as err:
        raise BadInput(f"{path.name} is not valid JSON: {err}")


def execute(home, action, wait_seconds=20):
    """Load everything, run action(hunt), save memory, redraw the screen."""
    config = read_json(home / "config.json")
    data_dir = config.get("data_dir")
    system = RegistrationSystem((home / config["registration_script"]).resolve(),
                                (home / data_dir).resolve() if data_dir else None)
    with lock(home, wait_seconds):
        memory, lost = store.load(home)
        before = copy.deepcopy(memory)
        hunt = Hunt(home, read_json(home / "request.json"), memory, system)
        if lost:
            hunt.today = date.today().isoformat()
            hunt.event("קובץ הזיכרון היה פגום. התחלתי זיכרון חדש, וההיסטוריה הקודמת אבדה.")
        result = action(hunt)
        store.save(home, memory)
        if memory != before:
            result = {**result, **update_screen(hunt, config.get("screen_note") or "")}
    return result


def update_screen(hunt, note):
    """The last step. The run is already saved, so whatever goes wrong here is reported and never stops it."""
    try:
        import dashboard  # here, so that even a broken dashboard.py cannot stop a run
        return {"dashboard": str(dashboard.write(hunt, note))}
    except Exception as err:
        return {"dashboard_error": f"the screen was not updated: {type(err).__name__}: {err}"}


def watch(home, seconds):
    """Repeat the quick check. Prints one line only when something happened."""
    print(f"watching every {seconds}s, Ctrl+C to stop", flush=True)
    while True:
        try:
            result = execute(home, lambda hunt: hunt.run(daily=False), wait_seconds=0)
        except Busy:
            result = {}
        if result.get("actions"):
            print(f"{datetime.now():%H:%M:%S} " + " | ".join(result["actions"]), flush=True)
        if result.get("status") == "done":
            print("the task is finished", flush=True)
            return
        time.sleep(seconds)


def stop_task(hunt):
    if hunt.memory["status"] != "done":
        hunt.today = hunt.now.date().isoformat()
        hunt.finish("stopped", "הפסקתי את המשימה, לפי בקשתך. הרישום הקיים, אם יש, לא השתנה.")
        hunt.memory["next_step"] = hunt.next_step()
    return hunt.summary()


def add_note(hunt, text):
    hunt.memory["notes"].append(text)
    return {"noted": text}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Course Hunter engine")
    parser.add_argument("--home", type=Path, required=True, help="the agent's folder")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "daily", "stop", "status", "timetable"):
        commands.add_parser(name)
    commands.add_parser("watch").add_argument("--every", type=int, default=300, help="seconds between checks")
    answer = commands.add_parser("answer")
    answer.add_argument("question_id")
    answer.add_argument("choice")
    commands.add_parser("switch").add_argument("group_id")
    commands.add_parser("note").add_argument("text")
    args = parser.parse_args()

    actions = {
        "check": lambda hunt: hunt.run(daily=False),
        "daily": lambda hunt: hunt.run(daily=True),
        "stop": stop_task,
        "status": lambda hunt: hunt.summary(),
        "timetable": lambda hunt: hunt.timetable(),
        "answer": lambda hunt: hunt.answer(args.question_id, args.choice),
        "switch": lambda hunt: hunt.requested_switch(args.group_id),
        "note": lambda hunt: add_note(hunt, args.text),
    }
    try:
        if args.command == "watch":
            watch(args.home, args.every)
            return
        result, code = execute(args.home, actions[args.command]), 0
    except BadInput as err:
        result, code = {"error": str(err)}, 1
    except Busy as err:
        result, code = {"error": str(err)}, 5
    except KeyboardInterrupt:
        return
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(code)


if __name__ == "__main__":
    main()
