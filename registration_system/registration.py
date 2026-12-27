"""Mock university registration system: the side the hunting agent uses.

    python registration.py courses              list all courses and their categories
    python registration.py category ספורט       seats and times for every course in a category
    python registration.py course 20417         seats and times for one course
    python registration.py register 20417 04    take a seat (lecture + practice group)
    python registration.py switch 01 --student-asked   move to another group
                                                (of another course: add --course 30102)
    python registration.py cancel --student-asked      give the seat back

Registering needs no confirmation here because it can be cancelled.
Cancelling and switching give up a seat that may not come back, so they need
--student-asked, which may be used only after the student explicitly asked for it.

Prints JSON.
Exit codes: 0 ok, 2 course or group not found, 3 system unavailable, 4 request refused.
"""

import argparse
import json
import sys
from pathlib import Path

from simulator import DEFAULT_DATA_DIR, SystemUnavailable, load_current_state, save_state


class NotFound(Exception):
    pass


class Refused(Exception):
    pass


def free_seats(record):
    return record["capacity"] - record["enrolled"]


def registration_is_open(state):
    return state["registration_opens"] <= state["system_date"] <= state["registration_closes"]


def get_course(state, course_id):
    if course_id not in state["courses"]:
        raise NotFound(f"course {course_id} not found")
    return state["courses"][course_id]


def describe_course(state, course_id):
    course = get_course(state, course_id)
    lecture = course.get("lecture")  # sport courses, for example, have only groups
    return {
        "id": course_id,
        "name": course["name"],
        "category": course.get("category"),
        "lecture": {**lecture, "free": free_seats(lecture)} if lecture else None,
        "groups": {gid: {**g, "free": free_seats(g)} for gid, g in course["groups"].items()},
    }


def describe_category(state, category):
    found = [cid for cid, course in state["courses"].items() if course.get("category") == category]
    if not found:
        raise NotFound(f"category {category} not found")
    return [describe_course(state, cid) for cid in found]


def register(state, course_id, group_id):
    course = get_course(state, course_id)
    if group_id not in course["groups"]:
        raise NotFound(f"group {group_id} not found in course {course_id}")
    if not registration_is_open(state):
        raise Refused("registration is closed")
    if state["registration"]:
        current = state["registration"]
        raise Refused(f"already registered to {current['course']} group {current['group']}")
    take_seat(course, group_id)
    state["registration"] = {
        "course": course_id,
        "group": group_id,
        "registered_on": state["system_date"],
    }


def take_seat(course, group_id, has_lecture_seat=False):
    lecture, group = course.get("lecture"), course["groups"][group_id]
    if lecture and not has_lecture_seat and free_seats(lecture) < 1:
        raise Refused("the lecture is full")
    if free_seats(group) < 1:
        raise Refused(f"group {group_id} is full")
    if lecture and not has_lecture_seat:
        lecture["enrolled"] += 1
    group["enrolled"] += 1


def give_up_seat(course, group_id, keep_lecture_seat=False):
    lecture = None if keep_lecture_seat else course.get("lecture")
    for record in filter(None, (lecture, course["groups"][group_id])):
        record["enrolled"] = max(0, record["enrolled"] - 1)


def switch(state, group_id, student_asked, course_id=None):
    """Move in one step: the old seat is given up only after the new one is taken.
    Inside one course the lecture seat is kept, so a full lecture is fine."""
    if not student_asked:
        raise Refused("switching needs --student-asked, after an explicit request from the student")
    if not state["registration"]:
        raise Refused("there is no registration to switch from")
    current = state["registration"]
    course_id = course_id or current["course"]
    course, same_course = get_course(state, course_id), course_id == current["course"]
    if group_id not in course["groups"]:
        raise NotFound(f"group {group_id} not found in course {course_id}")
    if same_course and group_id == current["group"]:
        raise Refused(f"already in group {group_id}")
    if not registration_is_open(state):
        raise Refused("registration is closed")
    take_seat(course, group_id, has_lecture_seat=same_course)
    give_up_seat(state["courses"][current["course"]], current["group"], keep_lecture_seat=same_course)
    state["registration"] = {"course": course_id, "group": group_id, "registered_on": state["system_date"]}


def cancel(state, student_asked):
    if not student_asked:
        raise Refused("cancelling needs --student-asked, after an explicit request from the student")
    if not state["registration"]:
        raise Refused("there is no registration to cancel")
    current = state["registration"]
    give_up_seat(state["courses"][current["course"]], current["group"])
    state["registration"] = None


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Use the mock registration system")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("courses")
    show = commands.add_parser("course")
    show.add_argument("course_id")
    commands.add_parser("category").add_argument("name")
    reg = commands.add_parser("register")
    reg.add_argument("course_id")
    reg.add_argument("group_id")
    move = commands.add_parser("switch")
    move.add_argument("group_id")
    move.add_argument("--course")
    move.add_argument("--student-asked", action="store_true")
    drop = commands.add_parser("cancel")
    drop.add_argument("--student-asked", action="store_true")
    args = parser.parse_args()

    result, exit_code = {}, 0
    try:
        state = load_current_state(args.data_dir)
        try:
            if args.command == "courses":
                result["courses"] = [
                    {"id": cid, "name": c["name"], "category": c.get("category")}
                    for cid, c in state["courses"].items()
                ]
            elif args.command == "category":
                result["courses"] = describe_category(state, args.name)
            elif args.command == "course":
                result["course"] = describe_course(state, args.course_id)
            elif args.command == "register":
                register(state, args.course_id, args.group_id)
                save_state(args.data_dir, state)
                result["done"] = "registered"
            elif args.command == "switch":
                switch(state, args.group_id, args.student_asked, args.course)
                save_state(args.data_dir, state)
                result["done"] = "switched"
            elif args.command == "cancel":
                cancel(state, args.student_asked)
                save_state(args.data_dir, state)
                result["done"] = "cancelled"
        except NotFound as err:
            result["error"], exit_code = str(err), 2
        except Refused as err:
            result["error"], exit_code = f"refused: {err}", 4
        result = {
            "synthetic": True,
            "semester": state["semester"],
            "system_date": state["system_date"],
            "registration_open": registration_is_open(state),
            "registration_closes": state["registration_closes"],
            "my_registration": state["registration"],
            **result,
        }
    except SystemUnavailable as err:
        result, exit_code = {"error": f"system unavailable: {err}"}, 3

    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
