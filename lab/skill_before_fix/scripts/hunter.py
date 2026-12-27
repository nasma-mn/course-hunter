"""Course Hunter engine: every step of the SOP that needs no judgement.

    python hunter.py --home AGENT_DIR check                quick check: register at once if a seat fits
    python hunter.py --home AGENT_DIR watch --every 300    repeat the quick check until the task ends
    python hunter.py --home AGENT_DIR daily                full daily run, writes the daily summary
    python hunter.py --home AGENT_DIR answer Q1 stop       apply the student's answer to a question
    python hunter.py --home AGENT_DIR stop                 the student asked to end the task
    python hunter.py --home AGENT_DIR note "..."           remember something for the next runs
    python hunter.py --home AGENT_DIR status               show open questions and current state

AGENT_DIR holds config.json, request.json, MEMORY.md, reports/ and outbox/.
Prints JSON. Exit codes: 0 ok, 1 bad input, 5 another run is in progress.
"""

import argparse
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
from rules import classify, request_issues, slot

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

    def read(self, course_id):
        code, data = self.call("course", course_id)
        return self.call("course", course_id) if code == 3 else (code, data)


class Hunt:
    def __init__(self, home, request, memory, system, now=None):
        self.home, self.request, self.memory, self.system = home, request, memory, system
        self.now = now or datetime.now()
        self.today = None     # the registration system's date once we have read it
        self.course = None    # what this run saw, before acting on it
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

    # ---- reading the system ---------------------------------------------

    def observe(self):
        """Read the course. Return "ok", "down", "missing" or "closed"."""
        code, data = self.system.read(self.request["course_id"])
        if code == 3:
            last = self.memory["daily"]["date"] if self.memory["daily"] else ""
            self.today = max(self.now.date().isoformat(), last)
            return "down"
        self.today = data["system_date"]
        if code != 0:
            return "missing"
        self.course = data["course"]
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
        if actual and actual["course"] != self.course["id"]:
            self.memory["registration"] = {**actual, "slot": f"קורס {actual['course']}"}
            self.memory["status"] = "paused"
            self.event(f"יש במערכת רישום לקורס אחר ({actual['course']}), שלא אני ביצעתי.", registration=True)
            self.ask("resume", "יש רישום לקורס אחר. להמשיך לחפש מקום בקורס שביקשת?", RESUME_OPTIONS)
        elif actual:
            self.memory["registration"] = self.describe(actual)
            self.event(f"במערכת מופיע רישום לקבוצה {actual['group']} שלא היה בזיכרון שלי. עדכנתי את הזיכרון.",
                       registration=True)
            if self.memory["status"] != "registered_searching":
                self.memory["status"] = "awaiting_answer"
                self.ask_about_registration()
        else:
            self.memory["registration"] = None
            self.memory["status"] = "paused"
            self.close("registered", "switch")
            self.event(f"הרישום לקבוצה {known['group']} כבר לא מופיע במערכת, ולא אני ביטלתי אותו.",
                       registration=True)
            self.ask("resume", "הרישום שלך כבר לא מופיע במערכת. להמשיך לחפש מקום?", RESUME_OPTIONS)

    def describe(self, registration):
        return {**registration, "slot": slot(self.course["groups"][registration["group"]])}

    # ---- registering ------------------------------------------------------

    def try_to_register(self, group_id):
        """Return "registered", "taken" or "unsure"."""
        code, data = self.system.call("register", self.request["course_id"], group_id)
        if code in (2, 4):
            self.event(f"התפנה מקום בקבוצה {group_id} וניסיתי להירשם, אבל ההרשמה נדחתה "
                       f"({refusal(data)}). אנסה שוב כשיתפנה מקום.", registration=True)
            return "taken"
        check_code, check = self.system.read(self.request["course_id"])
        actual = check.get("my_registration") if check_code == 0 else None
        if not actual or actual["group"] != group_id:
            self.memory["status"] = "paused"
            self.event(f"ניסיתי להירשם לקבוצה {group_id}, אבל לא הצלחתי לוודא שהרישום נקלט. לא אנסה שוב לבד.",
                       registration=True)
            self.ask("resume", f"לא בטוח שההרשמה לקבוצה {group_id} נקלטה. בדקי במערכת. להמשיך לחפש?",
                     RESUME_OPTIONS)
            return "unsure"
        self.memory["registration"] = self.describe(actual)
        self.memory["status"] = "awaiting_answer"
        self.memory["days_without_match"] = 0
        self.close("approve_group", "send_draft")
        if self.memory["draft"]["status"] == "ready":
            self.memory["draft"]["status"] = "cancelled"
        self.event(f"התפנה מקום בקבוצה {group_id} ({slot(self.course['groups'][group_id])}), ונרשמתי אליה.",
                   registration=True)
        self.ask_about_registration()
        return "registered"

    def ask_about_registration(self):
        registration, preferred = self.memory["registration"], self.preferred()
        options = [("stop", "להשאיר ולהפסיק לחפש")]
        if preferred and preferred != registration["group"]:
            options.append(("search", f"להשאיר ולהמשיך לחפש את קבוצה {preferred}"))
        options.append(("cancel", "לבטל את הרישום"))
        self.ask("registered", f"נרשמת ל\"{self.course['name']}\", קבוצה {registration['group']}, "
                               f"{registration['slot']}. מה לעשות?", options)

    def hunt(self, blocked):
        """Search for a seat. Return True if a fitting seat was found but may not be used yet."""
        lecture_open = self.course["lecture"]["free"] > 0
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

        askable = dict(partial)
        if self.request.get("auto_register") is not True:
            askable.update({g: ["אין לי הרשאה מראש להירשם לבד"] for g in matches})
        for question in self.close("approve_group", keep_keys=askable):
            self.event(f"המקום בקבוצה {question['key']} נתפס לפני שקיבלתי תשובה. סגרתי את השאלה.")

        if blocked:
            return bool(matches)
        if self.request.get("auto_register") is True:
            for group_id in matches:
                if self.try_to_register(group_id) != "taken":
                    return False
            matches = []
        for group_id, reasons in askable.items():
            self.ask("approve_group", f"התפנה מקום בקבוצה {group_id} ({slot(self.course['groups'][group_id])}). "
                                      f"{'; '.join(reasons)}. להירשם?", YES_NO, key=group_id)
        return bool(matches)

    def watch_preferred(self):
        preferred = self.preferred()
        is_free = preferred and self.course["groups"][preferred]["free"] > 0
        if is_free and self.memory["registration"]["group"] != preferred:
            self.ask("switch", f"התפנה מקום בקבוצה המועדפת {preferred} "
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
            elif self.memory["status"] == "registered_searching":
                self.watch_preferred()
        elif state == "closed":
            self.end_of_registration()
        elif state == "missing":
            issues.append({"key": "missing", "blocks": "register",
                           "text": f"קורס {self.request['course_id']} לא קיים במערכת. מה מספר הקורס הנכון?"})
        elif state == "down" and daily:
            self.count_down_day()

        if state != "down" and self.memory["status"] != "done":
            self.ask_about_request(issues)
        if daily and state == "ok" and first_today and self.memory["status"] == "searching" \
                and not waiting_for_student:
            self.count_day_without_match()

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
        code, data = self.system.read(self.request["course_id"])
        self.today = data["system_date"] if code == 0 else self.now.date().isoformat()
        self.course = data.get("course") if code == 0 else None
        first_today = not self.memory["daily"] or self.memory["daily"]["date"] != self.today
        path = self.write_daily("ok" if code == 0 else "down", first_today)
        return {"state": "done", "date": self.today, "report": str(path), **self.summary()}

    def end_of_registration(self):
        registration = self.memory["registration"]
        if registration and registration["course"] == self.course["id"]:
            self.finish("success", f"תקופת הרישום נסגרה. נשארת רשומה לקבוצה {registration['group']}.")
        else:
            self.finish("failure", "תקופת הרישום נסגרה בלי שהתפנה מקום שאפשר היה להירשם אליו.")

    def ask_about_request(self, issues):
        self.close("request", keep_keys={issue["key"] for issue in issues})
        for issue in issues:
            self.ask("request", issue["text"], [], key=issue["key"])

    def count_day_without_match(self):
        self.memory["days_without_match"] += 1
        days = self.memory["days_without_match"]
        if days >= DAYS_BEFORE_DRAFT and self.memory["draft"]["status"] == "none":
            self.memory["draft"] = {"status": "ready", "text": self.draft_text()}
            self.event(f"עברו {days} ימים בלי מקום מתאים, ולכן הכנתי טיוטת פנייה למזכירות. היא לא נשלחה.")
            self.ask("send_draft", "לשלוח את הפנייה למזכירות?", YES_NO)

    def draft_text(self):
        return (f"שלום רב,\nאני מנסה להירשם לקורס {self.course['id']}, \"{self.course['name']}\", "
                "ולא נמצאה קבוצת תרגול פנויה שמתאימה למערכת השעות שלי.\n"
                "האם יש רשימת המתנה, או אפשרות להוסיף מקום באחת הקבוצות?\n"
                "תודה,\n[שם הסטודנטית]")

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
            _, after = self.system.read(self.request["course_id"])
            course = after.get("course", self.course)
            if first_today:
                self.memory["previous_daily"] = self.memory["daily"]
            self.memory["daily"] = {
                "date": self.today,
                "seats": {"lecture": course["lecture"]["free"],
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
            return "הרישום בתוקף. ממתין שתחליטי אם להשאיר, להמשיך לחפש או לבטל."
        if status == "registered_searching":
            return f"הרישום בתוקף. ממשיך לעקוב אחרי קבוצה {self.request.get('preferred_group')}."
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
            self.event(f"בחרת להשאיר את הרישום ולהמשיך לחפש את קבוצה {self.preferred()}.")
        else:
            group = self.memory["registration"]["group"]
            code, data = self.system.call("cancel", "--student-asked")
            if code != 0:
                raise BadInput(f"cancel failed: {data.get('error')}")
            self.memory["registration"] = None
            self.memory["rejected_groups"].append(group)
            self.memory["status"] = "paused"
            self.event(f"ביטלתי את הרישום לקבוצה {group}, לפי בקשתך.", registration=True)
            self.ask("resume", "הרישום בוטל. להמשיך לחפש קבוצה אחרת?", RESUME_OPTIONS)

    def answer_approve_group(self, choice, group_id):
        if choice == "no":
            self.memory["rejected_groups"].append(group_id)
            self.event(f"לא אירשם לקבוצה {group_id}, לפי בקשתך.")
        else:
            self.try_to_register(group_id)

    def answer_switch(self, choice, group_id):
        old = self.memory["registration"]["group"]
        if choice == "no":
            self.finish("success", f"בחרת להישאר בקבוצה {old}. המשימה הושלמה.")
            return
        code, data = self.system.call("switch", group_id, "--student-asked")
        if code != 0:
            self.event(f"ניסיתי להחליף לקבוצה {group_id}, אבל זה נדחה ({refusal(data)}). "
                       f"נשארת רשומה לקבוצה {old}.", registration=True)
            return
        self.memory["registration"] = self.describe(data["my_registration"])
        self.event(f"החלפתי מקבוצה {old} לקבוצה {group_id}, לפי אישורך.", registration=True)
        self.finish("success", "את רשומה לקבוצה המועדפת. המשימה הושלמה.")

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
    """Load everything, run action(hunt), save memory."""
    config = read_json(home / "config.json")
    data_dir = config.get("data_dir")
    system = RegistrationSystem((home / config["registration_script"]).resolve(),
                                (home / data_dir).resolve() if data_dir else None)
    with lock(home, wait_seconds):
        memory, lost = store.load(home)
        hunt = Hunt(home, read_json(home / "request.json"), memory, system)
        if lost:
            hunt.today = date.today().isoformat()
            hunt.event("קובץ הזיכרון היה פגום. התחלתי זיכרון חדש, וההיסטוריה הקודמת אבדה.")
        result = action(hunt)
        store.save(home, memory)
    return result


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
    for name in ("check", "daily", "stop", "status"):
        commands.add_parser(name)
    commands.add_parser("watch").add_argument("--every", type=int, default=300, help="seconds between checks")
    answer = commands.add_parser("answer")
    answer.add_argument("question_id")
    answer.add_argument("choice")
    commands.add_parser("note").add_argument("text")
    args = parser.parse_args()

    actions = {
        "check": lambda hunt: hunt.run(daily=False),
        "daily": lambda hunt: hunt.run(daily=True),
        "stop": stop_task,
        "status": lambda hunt: hunt.summary(),
        "answer": lambda hunt: hunt.answer(args.question_id, args.choice),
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
