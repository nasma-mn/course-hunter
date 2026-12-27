"""Checks the engine against the SOP rules. Run: python -m unittest discover -s tests"""

import copy
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skill" / "course-hunter" / "scripts"))
sys.path.insert(0, str(ROOT / "registration_system"))

import dashboard  # noqa: E402
import hunter  # noqa: E402
import memory as store  # noqa: E402
import quick_check  # noqa: E402
import rules  # noqa: E402
import simulator  # noqa: E402
import timetable  # noqa: E402

REQUEST = {
    "course_id": "20417", "course_name": "מבוא ללמידת מכונה", "preferred_group": "01",
    "hard_constraints": [{"label": "עבודה", "day": "שלישי", "start": "14:00", "end": "20:00"},
                         {"label": "קורס אחר", "day": "שני", "start": "14:00", "end": "16:00"}],
    "preferences": [{"type": "not_before", "time": "09:00"}],
    "auto_register": True,
}
TIMES = {"01": ("רביעי", "10:00", "12:00"), "02": ("שני", "14:00", "16:00"), "03": ("שלישי", "16:00", "18:00"),
         "04": ("חמישי", "10:00", "12:00"), "05": ("רביעי", "08:00", "10:00")}


class FakeSystem:
    """In-memory registration system. Seats are set directly by each test."""

    def __init__(self):
        self.day, self.lecture, self.open, self.down = 0, 1, True, False
        self.free = dict.fromkeys(TIMES, 0)
        self.registration = None
        self.steal = set()      # someone else takes these seats first
        self.lose_write = False  # says "registered" but nothing is saved
        self.calls = []

    @property
    def date(self):
        return (datetime(2026, 12, 26) + timedelta(days=self.day)).date().isoformat()

    def read(self, command, course_id):
        assert command == "course"
        if self.down:
            return 3, {"error": "down"}
        data = {"system_date": self.date, "registration_open": self.open,
                "my_registration": copy.deepcopy(self.registration)}
        if course_id != "20417":
            return 2, {**data, "error": "not found"}
        groups = {g: {"day": d, "start": s, "end": e, "free": self.free[g]} for g, (d, s, e) in TIMES.items()}
        lecture = {"day": "שני", "start": "10:00", "end": "13:00", "free": self.lecture}
        return 0, {**data, "course": {"id": "20417", "name": "מבוא ללמידת מכונה",
                                      "lecture": lecture, "groups": groups}}

    def call(self, command, *args):
        self.calls.append((command, *args))
        if command == "register":
            group = args[1]
            if group in self.steal:
                self.free[group] = 0
                return 4, {"error": f"refused: group {group} is full"}
            if not self.lose_write:
                self.free[group] -= 1
                self.lecture -= 1
                self.registration = {"course": args[0], "group": group, "registered_on": self.date}
            return 0, {}
        if command == "cancel":
            self.free[self.registration["group"]] += 1
            self.lecture += 1
            self.registration = None
            return 0, {"my_registration": None}
        if command == "switch":
            if self.free[args[0]] < 1:
                return 4, {"error": "refused: group is full"}
            self.free[args[0]] -= 1
            self.free[self.registration["group"]] += 1
            self.registration = {**self.registration, "group": args[0]}
            return 0, {"my_registration": self.registration}
        raise AssertionError(command)


class Runner(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.system = FakeSystem()
        self.request = copy.deepcopy(REQUEST)

    def act(self, action):
        """Every run goes through MEMORY.md on disk, exactly like separate processes."""
        memory, _ = store.load(self.home)
        hunt = hunter.Hunt(self.home, self.request, memory, self.system, datetime(2026, 12, 26, 7, 0))
        result = action(hunt)
        store.save(self.home, memory)
        return result

    def daily(self):
        return self.act(lambda h: h.run(daily=True))

    def check(self):
        return self.act(lambda h: h.run(daily=False))

    def answer(self, kind, choice):
        question = next(q for q in store.open_questions(self.memory) if q["kind"] == kind)
        return self.act(lambda h: h.answer(question["id"], choice))

    @property
    def memory(self):
        return store.load(self.home)[0]

    def kinds(self):
        return [q["kind"] for q in store.open_questions(self.memory)]

    def report(self):
        return (self.home / "reports" / f"{self.system.date}.md").read_text(encoding="utf-8")

    def next_day(self):
        self.system.day += 1


class HunterTest(Runner):
    # decision 1 + 2: which seats are taken without asking

    def test_fitting_group_is_taken_at_once(self):
        self.system.free["04"] = 1
        self.assertEqual(self.check()["status"], "awaiting_answer")
        self.assertEqual(self.system.registration["group"], "04")

    def test_preferred_group_wins(self):
        self.system.free.update({"01": 1, "04": 5})
        self.check()
        self.assertEqual(self.system.registration["group"], "01")
        question = store.open_questions(self.memory)[0]
        self.assertEqual([o["choice"] for o in question["options"]], ["stop", "cancel"])

    def test_clashing_group_is_never_taken(self):
        self.system.free.update({"02": 3, "03": 3})
        self.daily()
        self.assertEqual(self.system.calls, [])
        self.assertIn("יש מקום בקבוצה 03, אבל היא מתנגשת עם עבודה", self.report())
        self.assertIn("יום 1 ברצף", self.memory["events"][-1]["text"])

    def test_early_group_asks_first(self):
        self.system.free["05"] = 1
        self.check()
        self.assertEqual((self.system.calls, self.kinds()), ([], ["approve_group"]))
        self.answer("approve_group", "yes")
        self.assertEqual(self.system.registration["group"], "05")

    def test_full_lecture_blocks_registration(self):
        self.system.lecture, self.system.free["01"] = 0, 1
        self.check()
        self.assertEqual(self.system.calls, [])

    def test_no_permission_means_ask(self):
        self.request["auto_register"] = None
        self.system.free["04"] = 1
        self.daily()
        self.assertEqual((self.system.calls, self.kinds()), ([], ["approve_group"]))
        self.assertEqual(self.memory["days_without_match"], 0)

    # trying again every time a seat opens

    def test_tries_again_each_time_a_seat_opens(self):
        self.system.steal = {"04"}
        for _ in range(3):
            self.system.free["04"] = 1
            self.check()
        self.assertEqual(self.system.calls.count(("register", "20417", "04")), 3)
        self.system.steal, self.system.free["04"] = set(), 1
        self.check()
        self.assertEqual(self.system.registration["group"], "04")
        self.daily()
        self.assertEqual(self.report().count("המקום כבר נתפס"), 3)

    def test_next_fitting_group_when_first_is_taken(self):
        self.system.steal = {"01"}
        self.system.free.update({"01": 1, "04": 1})
        self.check()
        self.assertEqual(self.system.registration["group"], "04")

    def test_unverified_registration_stops_and_asks(self):
        self.system.lose_write, self.system.free["04"] = True, 1
        self.assertEqual(self.check()["status"], "paused")
        self.check()
        self.assertEqual(len(self.system.calls), 1)

    # decision 3: after registering

    def test_keep_searching_then_switch(self):
        self.system.free["04"] = 1
        self.check()
        self.answer("registered", "search")
        self.system.free["01"] = 1
        self.check()
        self.assertEqual((self.system.registration["group"], self.kinds()), ("04", ["switch"]))
        self.assertEqual(self.answer("switch", "yes")["outcome"], "success")
        self.assertEqual(self.system.registration["group"], "01")

    def test_daily_check_is_logged_once_while_searching_for_the_preferred_group(self):
        self.system.free["04"] = 1
        self.daily()
        self.answer("registered", "search")
        self.next_day()
        self.daily()
        self.daily()
        self.assertEqual(self.report().count("קבוצה 01 עדיין מלאה"), 1)

    def test_switch_question_closes_when_seat_is_gone(self):
        self.system.free["04"] = 1
        self.check()
        self.answer("registered", "search")
        self.system.free["01"] = 1
        self.check()
        self.system.free["01"] = 0
        self.check()
        self.assertEqual((self.kinds(), self.system.registration["group"]), ([], "04"))

    def test_cancel_pauses_and_never_retakes_the_group(self):
        self.system.free["04"] = 1
        self.check()
        self.answer("registered", "cancel")
        self.check()
        self.assertIsNone(self.system.registration)
        self.answer("resume", "yes")
        self.check()
        self.assertIsNone(self.system.registration)
        self.system.free["01"] = 1
        self.check()
        self.assertEqual((self.system.registration["group"], self.kinds()), ("01", ["registered"]))

    def test_request_changed_after_registering(self):
        """Lab case 3: the constraint that ruled out the preferred group is dropped later."""
        self.request["preferred_group"] = "03"
        self.system.lecture = 2
        self.system.free.update({"03": 1, "04": 1})
        self.check()
        with self.assertRaises(hunter.BadInput):
            self.act(lambda h: h.requested_switch("03"))
        self.request["hard_constraints"] = []
        self.check()
        question = store.open_questions(self.memory)[0]
        self.assertEqual([o["choice"] for o in question["options"]], ["stop", "search", "cancel"])
        self.assertEqual(self.act(lambda h: h.requested_switch("03"))["outcome"], "success")
        self.assertEqual((self.system.registration["group"], self.kinds()), ("03", []))

    def test_requested_switch_to_a_full_group_keeps_the_seat(self):
        self.system.free["04"] = 1
        self.check()
        self.act(lambda h: h.requested_switch("01"))
        self.assertEqual((self.system.registration["group"], self.memory["status"]), ("04", "awaiting_answer"))

    # decision 4: secretary draft

    def test_draft_after_two_days_once_and_only_sent_on_approval(self):
        self.daily()
        self.daily()  # same day again: must not count twice
        self.assertEqual(self.memory["days_without_match"], 1)
        self.next_day()
        self.check()  # quick checks do not count
        self.daily()
        self.assertEqual((self.memory["draft"]["status"], self.kinds()), ("ready", ["send_draft"]))
        self.assertFalse((self.home / "outbox").exists())
        self.next_day()
        self.daily()
        self.assertEqual(self.kinds(), ["send_draft"])
        self.answer("send_draft", "yes")
        self.assertEqual(len(list((self.home / "outbox").iterdir())), 1)

    def test_draft_is_cancelled_when_a_seat_is_found(self):
        self.daily()
        self.next_day()
        self.daily()
        self.system.free["04"] = 1
        self.check()
        self.assertEqual((self.memory["draft"]["status"], self.kinds()), ("cancelled", ["registered"]))
        self.assertIn("ביטלתי את טיוטת הפנייה", self.memory["events"][-1]["text"])

    def test_draft_has_no_placeholder(self):
        self.daily()
        self.next_day()
        self.daily()
        self.assertNotIn("[", self.memory["draft"]["text"])

    # decision 5: silence

    def test_three_reminders_then_quiet_but_still_open(self):
        self.system.free["04"] = 1
        self.daily()
        counts = []
        for _ in range(5):
            self.next_day()
            self.daily()
            self.daily()
            counts.append(store.open_questions(self.memory)[0]["reminders"])
        self.assertEqual(counts, [1, 2, 3, 3, 3])
        self.assertEqual(self.system.registration["group"], "04")

    # daily summary of registration changes

    def test_summary_shows_change_made_between_summaries(self):
        self.daily()
        self.assertIn("זה הסיכום הראשון", self.report())
        self.assertIn("(נכון לשעה 07:00)", self.report())
        self.system.free["04"] = 1
        self.check()
        self.next_day()
        self.daily()
        self.assertIn("| לא רשומה | רשומה לקבוצה 04 (חמישי 10:00-12:00) |", self.report())
        self.assertIn("ונרשמתי אליה", self.report())
        self.next_day()
        self.daily()
        self.assertIn("אין שינוי ברישום מאז הסיכום הקודם", self.report())
        self.assertNotIn("ונרשמתי אליה", self.report())

    def test_same_day_rerun_keeps_one_full_summary(self):
        self.daily()
        self.next_day()
        self.system.free["04"] = 1
        self.daily()
        first = self.report()
        self.daily()
        self.assertEqual(len(list((self.home / "reports").iterdir())), 2)
        self.assertIn("| לא רשומה | רשומה לקבוצה 04 (חמישי 10:00-12:00) |", first)
        self.assertIn("| לא רשומה | רשומה לקבוצה 04 (חמישי 10:00-12:00) |", self.report())
        self.assertIn("ונרשמתי אליה", self.report())

    def test_final_summary_after_task_ends(self):
        self.system.free["04"] = 1
        self.daily()
        self.answer("registered", "cancel")
        self.answer("resume", "no")
        self.next_day()
        self.assertIn("report", self.daily())
        self.assertIn("ביטלתי את הרישום לקבוצה 04", self.report())
        self.next_day()
        self.assertNotIn("report", self.daily())

    def test_change_made_outside_the_agent_is_reported(self):
        self.system.free["04"] = 1
        self.daily()
        self.system.registration = None
        self.next_day()
        self.daily()
        self.assertIn("לא אני ביטלתי", self.report())
        self.assertEqual(self.memory["status"], "paused")

    # failures and bad input

    def test_down_day_is_not_counted(self):
        self.system.down = True
        self.daily()
        self.daily()
        memory = self.memory
        self.assertEqual((memory["days_without_match"], memory["days_system_down"]), (0, 1))

    def test_registration_closes(self):
        self.daily()
        self.system.open = False
        self.next_day()
        self.assertEqual(self.daily()["outcome"], "failure")

    def test_missing_constraints_and_contradictions_block_registration(self):
        self.system.free["04"] = 1
        for change in ({"hard_constraints": None}, {"course_name": "מבני נתונים"}, {"unclear": ["איזו בקשה בתוקף?"]},
                       {"hard_constraints": [{"label": "עבודה", "day": "שלישי"}]}):
            with self.subTest(change):
                (self.home / "MEMORY.md").unlink(missing_ok=True)
                self.request = {**REQUEST, **change}
                self.check()
                self.assertEqual((self.system.calls, self.kinds()), ([], ["request"]))
        self.request = REQUEST
        self.check()
        self.assertEqual((self.system.registration["group"], self.kinds()), ("04", ["registered"]))

    def test_shortened_course_name_is_accepted(self):
        """Lab case 2: the number is right and the name is only shorter."""
        actual = "מבוא ללמידת מכונה"
        for asked in ("למידת מכונה", "מבוא ללמידת מכונה", "למידת  מכונה"):
            self.assertTrue(rules.same_course_name(asked, actual), asked)
        for asked in ("מבני נתונים", "למידת שפה", "ידת מכונה"):
            self.assertFalse(rules.same_course_name(asked, actual), asked)
        self.assertFalse(rules.same_course_name("מבני נתונים", "מדעי הנתונים"))

    def test_missing_hours_question_does_not_ask_for_the_day_again(self):
        self.assertNotIn("באיזה יום", rules.constraint_question({"label": "עבודה", "day": "שלישי"}))

    def test_group_is_not_called_fitting_while_a_constraint_is_incomplete(self):
        """Lab round 3, case 2: work is on Tuesday, but the hours are not known yet."""
        self.request["hard_constraints"] = [{"label": "עבודה", "day": "שלישי"}]
        self.daily()
        rows = {line.split("|")[1].strip(): line for line in self.report().splitlines() if line.startswith("| קבוצה")}
        self.assertIn("עוד לא ידוע: חסרים פרטים על עבודה", rows["קבוצה 03"])
        self.assertNotIn("עוד לא ידוע", rows["קבוצה 04"])

    def test_yesterdays_actions_carry_their_date(self):
        self.daily()
        self.next_day()
        self.daily()
        asked_on = self.system.date
        self.answer("send_draft", "no")
        self.next_day()
        self.daily()
        self.assertIn(f"- {asked_on}: לא שלחתי את הפנייה", self.report())
        self.assertIn("\n- בדיקה יומית:", self.report())

    def test_timetable_follows_the_registration(self):
        self.daily()
        self.assertNotIn("הלוז השבועי", self.report())
        with self.assertRaises(hunter.BadInput):
            self.act(lambda h: h.timetable())
        self.system.free["04"] = 1
        self.next_day()
        self.daily()
        self.assertIn("| חמישי | 10:00-12:00 | מבוא ללמידת מכונה (20417): תרגול, קבוצה 04 |", self.report())
        before = (self.home / "MEMORY.md").read_text(encoding="utf-8")
        result = self.act(lambda h: h.timetable())
        self.assertEqual([(i["day"], i["start"], i["kind"]) for i in result["week"]],
                         [("שני", "10:00", "הרצאה"), ("שני", "14:00", "אילוץ"),
                          ("שלישי", "14:00", "אילוץ"), ("חמישי", "10:00", "תרגול, קבוצה 04")])
        self.assertIn('"start": "2017-01-05T10:00:00", "end": "2017-01-05T12:00:00"', result["cheesefork_script"])
        self.assertEqual(before, (self.home / "MEMORY.md").read_text(encoding="utf-8"))

    def test_timetable_moves_with_a_switch_and_disappears_with_a_cancel(self):
        self.system.free["04"] = 1
        self.daily()
        self.system.free["01"] = 1
        self.act(lambda h: h.requested_switch("01"))
        kinds = [i["kind"] for i in self.act(lambda h: h.timetable())["week"]]
        self.assertIn("תרגול, קבוצה 01", kinds)
        self.assertNotIn("תרגול, קבוצה 04", kinds)
        self.system.registration = None
        with self.assertRaises(hunter.BadInput):
            self.act(lambda h: h.timetable())

    def test_timetable_of_a_course_without_a_lecture(self):
        course = {"name": "ספורט", "lecture": None, "groups": {"30102/02": {
            "course": "30102", "group": "02", "course_name": "פילאטיס", "lecture": None,
            "day": "חמישי", "start": "16:00", "end": "17:00"}}}
        items = timetable.week({"course": "30102", "group": "02"}, course, {"hard_constraints": [{"label": "עבודה", "day": "שלישי"}]})
        self.assertEqual([(i["title"], i["kind"]) for i in items], [("פילאטיס (30102)", "קבוצה 02")])

    def test_quick_check_speaks_only_when_something_happened(self):
        def execute(_home, action, wait_seconds):
            return self.act(action)

        with mock.patch.object(hunter, "execute", execute):
            self.assertEqual(quick_check.check(self.home), ("ok", None))
            self.system.free["04"] = 1
            line, news = quick_check.check(self.home)
            self.assertIn("ונרשמתי אליה", line)
            self.assertIn("מה לעשות", news)
            self.assertIsNone(quick_check.check(self.home)[1])  # the same question is not announced twice

    def test_quick_check_steps_aside_for_another_run(self):
        with mock.patch.object(hunter, "execute", side_effect=hunter.Busy):
            self.assertIsNone(quick_check.check(self.home)[1])

    def test_no_course_number_means_no_check(self):
        self.request.update(course_id=None, course_name=None)
        self.assertEqual((self.daily()["state"], self.kinds()), ("no_request", ["request"]))

    def test_unknown_course(self):
        self.request["course_id"] = "99999"
        self.assertEqual((self.daily()["state"], self.kinds()), ("missing", ["request"]))

    def test_preferred_group_that_clashes(self):
        self.request["preferred_group"] = "03"
        self.system.free.update({"03": 1, "04": 1})
        self.check()
        self.assertEqual(self.system.registration["group"], "04")
        self.assertIn("request", self.kinds())

    def test_damaged_memory_recovers_the_registration(self):
        self.system.free["04"] = 1
        self.check()
        (self.home / "MEMORY.md").write_text("broken", encoding="utf-8")
        self.check()
        self.assertEqual(self.memory["registration"]["group"], "04")
        self.assertTrue((self.home / "MEMORY.damaged.md").exists())

    def test_wrong_answer_is_refused(self):
        self.system.free["04"] = 1
        self.check()
        with self.assertRaises(hunter.BadInput):
            self.answer("registered", "yes")

    def test_touching_hours_do_not_clash(self):
        early = {"day": "שלישי", "start": "12:00", "end": "14:00"}
        self.assertEqual(rules.classify(early, REQUEST)[0], "match")

    def test_only_one_run_at_a_time(self):
        with hunter.lock(self.home, 0), self.assertRaises(hunter.Busy):
            with hunter.lock(self.home, 0):
                pass


class DashboardTest(Runner):
    """The screen is redrawn at the end of every run, through the same door the real runs use."""

    def setUp(self):
        super().setUp()
        (self.home / "config.json").write_text(
            json.dumps({"registration_script": "unused", "screen_note": "מערכת מדומה"}), encoding="utf-8")
        self.write_request()
        patch = mock.patch.object(hunter, "RegistrationSystem", lambda *_: self.system)
        patch.start()
        self.addCleanup(patch.stop)

    def write_request(self, **changes):
        self.request.update(changes)
        (self.home / "request.json").write_text(json.dumps(self.request, ensure_ascii=False), encoding="utf-8")

    def act(self, action):
        return hunter.execute(self.home, action)

    def screen(self):
        return (self.home / "dashboard.html").read_text(encoding="utf-8")

    def section(self, name):
        page = self.screen()
        start = page.index(f"<section class='{name}" if f"<section class='{name}" in page else f'<section class="{name}')
        return page[start:page.index("</section>", start)]

    def test_every_kind_of_run_redraws_the_screen(self):
        self.daily()
        self.assertIn("מתחילים לחפש", self.screen())
        self.assertIn("מערכת מדומה", self.screen())
        self.system.day, self.system.free["04"] = 1, 1
        self.check()
        self.assertIn("נתפס לך מקום!", self.screen())
        self.assertIn("נתפס בשבילך", self.section("seats"))
        self.assertIn("מתוכנן להמשך", self.section("next"))  # this day has no daily summary yet
        self.daily()
        self.assertIn("מתוכנן למחר", self.section("next"))
        self.answer("registered", "stop")
        self.assertIn("סיימנו, יש לך מקום!", self.screen())
        self.assertIn("אין החלטות פתוחות", self.section("decide"))

    def test_looking_does_not_redraw(self):
        self.daily()
        (self.home / "dashboard.html").unlink()
        self.assertNotIn("dashboard", self.act(lambda h: h.summary()))
        self.assertFalse((self.home / "dashboard.html").exists())

    def test_advice_is_apart_from_facts_and_the_letter_is_readable(self):
        self.daily()
        self.assertNotIn("המלצה", self.screen())
        self.system.day = 1
        self.daily()
        self.assertIn("זו המלצה ולא עובדה", self.section("tip"))
        self.assertIn("לשלוח את הפנייה למזכירות?", self.section("decide"))
        self.assertIn("שלום רב", self.section("decide"))
        self.assertNotIn("<button", self.screen())

    def test_a_broken_screen_never_stops_a_run(self):
        self.system.free["04"] = 1
        with mock.patch.object(dashboard, "render", side_effect=KeyError("oops")):
            result = self.daily()
            self.system.day = 1
            line, _ = quick_check.check(self.home)
        self.assertIn("the screen was not updated", result["dashboard_error"])
        self.assertIn("the screen was not updated", line)
        self.assertEqual(self.system.registration["group"], "04")
        self.assertEqual(self.memory["registration"]["group"], "04")
        self.assertTrue(Path(result["report"]).exists())

    def test_system_down_is_said_and_the_seats_are_not_guessed(self):
        self.daily()
        self.system.day, self.system.down = 1, True
        self.daily()
        self.assertIn("מערכת הרישום לא ענתה", self.screen())
        self.assertNotIn("<table>", self.screen())

    def test_no_course_yet(self):
        self.write_request(course_id="99999", course_name=None)
        self.daily()
        self.assertIn("עוד אין קורס לבדוק", self.screen())

    def test_full_lecture_is_shown(self):
        self.system.lecture, self.system.free["01"] = 0, 1
        self.daily()
        self.assertIn("בלי מקום בהרצאה אי אפשר להירשם", self.section("seats"))

    def test_text_from_the_request_cannot_become_page_code(self):
        self.write_request(hard_constraints=[
            {"label": "<script>x</script>", "day": "שישי", "start": "07:00", "end": "22:00"}])
        self.daily()
        self.assertNotIn("<script", self.screen())
        self.assertIn("repeat(6,1fr)", self.section("week"))  # Friday is added when it is needed


class NameAndCategoryTest(Runner):
    """Finding a course by name, or any course in a category, against the real mock system."""

    def setUp(self):
        super().setUp()
        self.data = self.home / "data"
        self.data.mkdir()
        initial = simulator.read_json(simulator.DEFAULT_DATA_DIR / "initial_state.json")
        (self.data / "initial_state.json").write_text(json.dumps({**initial, "auto_advance": False}), encoding="utf-8")
        self.system = hunter.RegistrationSystem(ROOT / "registration_system" / "registration.py", self.data)
        self.request.update(course_id=None, course_name=None, category="קורסי ספורט", preferred_group=None)
        self.seats({"30101/01": 0, "30101/02": 0, "30102/01": 1, "30102/02": 0, "30103/01": 0})

    def seats(self, free, days=0):
        state = simulator.load_current_state(self.data)
        for _ in range(days):
            simulator.advance_one_day(state, {"days": {}})
        for key, count in free.items():
            course, unit = key.split("/")
            simulator.set_enrolled(state, course, unit,
                                   simulator.find_unit(state, course, unit)["capacity"] - count)
        simulator.save_state(self.data, state)

    @property
    def registered(self):
        now = simulator.load_current_state(self.data)["registration"]
        return now and f"{now['course']}/{now['group']}"

    def last_report(self):
        return sorted((self.home / "reports").iterdir())[-1].read_text(encoding="utf-8")

    def question(self):
        return store.open_questions(self.memory)[0]

    def test_category_on_the_screen(self):
        self.seats({"30102/02": 3})
        self.act(lambda h: (h.run(daily=True), dashboard.write(h)))
        page = (self.home / "dashboard.html").read_text(encoding="utf-8")
        self.assertIn('קבוצה 02 של &quot;פילאטיס&quot;', page)
        self.assertEqual(page.count("class='mine'"), 1)
        self.assertIn("פילאטיס (30102)", page)

    def test_category_takes_one_fitting_course(self):
        self.daily()
        self.assertIsNone(self.registered)  # the only free group is on Tuesday, during work
        self.assertIn('יש מקום בקבוצה 01 של "פילאטיס", אבל היא מתנגשת עם עבודה', self.last_report())
        self.seats({"30101/02": 1, "30102/02": 3})
        self.assertEqual(self.check()["registration"], 'רשומה לקבוצה 02 של "פילאטיס" (חמישי 16:00-17:00)')
        self.assertEqual([o["choice"] for o in self.question()["options"]], ["stop", "cancel"])
        self.assertIn('נרשמת ל"פילאטיס", קבוצה 02', self.question()["text"])
        self.check()
        self.assertEqual(self.registered, "30102/02")
        self.assertEqual(self.answer("registered", "stop")["outcome"], "success")

    def test_category_preference_for_one_course_asks_before_another(self):
        self.request["preferences"] = [{"type": "course", "name": "יוגה"}]
        self.seats({"30102/02": 3})
        self.check()
        self.assertEqual((self.registered, self.kinds()), (None, ["approve_group"]))
        self.assertIn("עדיף יוגה", self.question()["text"])
        self.seats({"30101/02": 1})
        self.check()
        self.assertEqual(self.registered, "30101/02")

    def test_category_asks_about_one_group_at_a_time(self):
        self.request["auto_register"] = False
        self.seats({"30101/01": 1, "30101/02": 1, "30102/02": 3})
        self.check()
        self.assertEqual([q["key"] for q in store.open_questions(self.memory)], ["30102/02"])
        self.answer("approve_group", "no")
        self.check()
        self.assertEqual([q["key"] for q in store.open_questions(self.memory)], ["30101/01"])
        self.answer("approve_group", "yes")
        self.assertEqual(self.registered, "30101/01")

    def test_category_switch_between_courses_and_cancel(self):
        self.seats({"30102/02": 1})
        self.check()
        self.act(lambda h: h.requested_switch("30101/02"))  # full: the seat is kept
        self.assertEqual(self.registered, "30102/02")
        self.seats({"30101/02": 1})
        self.act(lambda h: h.requested_switch("30101/02"))
        self.assertEqual((self.registered, self.kinds()), ("30101/02", ["registered"]))
        self.answer("registered", "cancel")
        self.answer("resume", "yes")
        self.check()
        self.assertEqual(self.registered, "30102/02")  # not the group that was just cancelled

    def test_category_draft_and_changes_between_days(self):
        self.daily()
        self.seats({"30102/01": 0, "30101/01": 0, "30101/02": 0, "30102/02": 0, "30103/01": 0}, days=1)
        self.daily()
        self.assertIn('לאחד הקורסים בקטגוריה "ספורט"', self.memory["draft"]["text"])
        self.assertIn('| קבוצה 01 של "פילאטיס" (30102/01) | שלישי 17:00-18:00 | 1 | **0** |', self.last_report())

    def test_course_in_a_category_needs_its_lecture_too(self):
        self.request.update(category="מדעי המחשב", hard_constraints=[])
        full = {"20417/lecture": 0, "20325/lecture": 0, "20588/lecture": 0}
        self.seats({**full, "20417/04": 1, "20588/01": 1})
        self.check()
        self.assertIsNone(self.registered)
        self.request["hard_constraints"] = [{"label": "עבודה", "day": "חמישי", "start": "14:00", "end": "15:00"}]
        self.seats({"20588/lecture": 1})  # its lecture is during work, its groups are not
        self.check()
        self.assertIsNone(self.registered)
        self.request["hard_constraints"] = []
        self.check()
        self.assertEqual(self.registered.split("/")[0], "20588")

    def test_unknown_category_shows_what_exists(self):
        self.request["category"] = "אמנות"
        self.assertEqual((self.daily()["state"], self.kinds()), ("missing", ["request"]))
        self.assertIn("מדעי המחשב, ספורט", self.question()["text"])

    def test_course_found_by_name(self):
        self.request.update(course_name="למידת מכונה", category=None)
        self.seats({"20417/lecture": 1, "20417/04": 1})
        self.check()
        self.assertEqual(self.registered, "20417/04")
        self.check()
        found = [e for e in self.memory["events"] if "מצאתי את קורס 20417" in e["text"]]
        self.assertEqual(len(found), 1)

    def test_name_that_fits_several_courses_or_none(self):
        self.request.update(course_name="נתונים", category=None)
        self.check()
        self.assertIn("מבני נתונים (20325), מדעי הנתונים (20588)", self.question()["text"])
        self.request["course_name"] = "אלגברה"
        self.check()
        self.assertEqual(len(self.kinds()), 1)
        self.assertIn('לא מצאתי קורס בשם "אלגברה"', self.question()["text"])
        self.assertIsNone(self.registered)
        self.request["course_name"] = "מבני נתונים"
        self.check()
        self.assertEqual(self.registered.split("/")[0], "20325")

    def test_stopping_a_request_without_a_course(self):
        self.request["category"] = None
        self.daily()
        self.act(hunter.stop_task)
        self.assertIn("report", self.daily())


if __name__ == "__main__":
    unittest.main()
