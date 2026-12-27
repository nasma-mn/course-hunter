"""AGENT_DIR/dashboard.html: one Hebrew screen, rewritten at the end of every run. Facts and advice are kept apart.

It only shows. There is no button on it, so a decision is always given to the agent in the chat.
"""

import html
import re
from math import ceil

from characters import place
from memory import open_questions, write_atomic
from report import FIT_LABELS, events_for, last_summary_before
from rules import DAYS, classify, group_label, slot, undecided_constraint
from timetable import week

MAX_REMINDERS = 3


def e(text):
    """Escape, and keep an hour range like 14:00-20:00 on one line."""
    return re.sub(r"\d\d:\d\d-\d\d:\d\d", r"<bdi>\g<0></bdi>", html.escape(text))


def day(date):
    return f"{int(date[8:10])}.{int(date[5:7])}"


def bullets(texts):
    return "<ul>" + "".join(f"<li>{e(text)}</li>" for text in texts) + "</ul>"


def same_group(a, b):
    return bool(a and b) and (a["course"], a["group"]) == (b["course"], b["group"])


def advice(memory, preferred):
    """What the agent would do, and why. The decision stays hers."""
    waiting = {q["kind"]: q for q in open_questions(memory)}
    if "switch" in waiting:
        return "להחליף", "זו הקבוצה שביקשת, וההחלפה נעשית בצעד אחד, בלי להישאר בלי מקום."
    if any(o["choice"] == "search" for o in waiting.get("registered", {}).get("options", [])):
        return "להשאיר ולהמשיך לחפש", f"המקום שלך נשמר, ואם תתפנה {preferred} אשאל אותך לפני שאחליף."
    if "send_draft" in waiting:
        return ("לאשר את הפנייה למזכירות", f"עברו {memory['days_without_match']} ימים בלי מקום מתאים. "
                                           "אם יתפנה מקום לפני כן, אירשם ואבטל אותה.")
    return None


def plan(memory, date):
    """Return (heading, what will happen without her)."""
    summarized = memory["daily"] and memory["daily"]["date"] == date
    if memory["status"] == "done":
        return "מתוכנן למחר", ["המשימה הסתיימה. לא מתוכננת בדיקה נוספת."]
    steps = ["ב-07:00 אבדוק את כל הקבוצות ואכתוב סיכום חדש." if summarized
             else "בריצה היומית הבאה, ב-07:00, אכתוב סיכום של כל מה שהשתנה."]
    if memory["next_step"]:
        steps.append(memory["next_step"])
    waiting = [q["reminders"] for q in open_questions(memory) if q["reminders"] < MAX_REMINDERS]
    if waiting:
        steps.append(f"אם לא תעני, אזכיר לך (תזכורת {max(waiting) + 1} מתוך {MAX_REMINDERS}).")
    return "מתוכנן למחר" if summarized else "מתוכנן להמשך", steps


def headline(memory, previous, changed):
    now = memory["registration"]
    if memory["status"] == "done":
        return "סיימנו, יש לך מקום!" if now else "המשימה הסתיימה"
    if changed:
        return "נתפס לך מקום!" if now and not (previous or {}).get("registration") else "הרישום השתנה"
    return "אין שינוי ברישום" if previous else "מתחילים לחפש"


def state(registration):
    return (f"<b>רשומה</b><span>{e(group_label(registration))}</span><span>{e(registration['slot'])}</span>"
            if registration else "<b>לא רשומה</b>")


def change_section(memory, previous, changed):
    now, history = memory["registration"], []
    for date in sorted({x["date"] for x in memory["events"]}):
        moves = [x for x in memory["events"] if x["date"] == date and x["registration"]]
        history += [(date, f"{x['time']}: {x['text']}", "hit") for x in moves] or [(date, "בלי שינוי", "")]
    log = "".join(f"<li class='{kind}'><b>{day(date)}</b><span>{e(text)}</span></li>" for date, text, kind in history[-5:])
    before = state(previous["registration"]) if previous else "<b>אין</b><span>עוד לא היה סיכום</span>"
    prize = place("chair_caught", 170) if now else place("chair", 170, flip=True)
    return f"""<section class="change"><h2>מה השתנה ברישום</h2>
<div class="swap"><div class="was"><h3>בסיכום הקודם{' (' + day(previous['date']) + ')' if previous else ''}</h3>{before}</div>
<div class="arrow" aria-hidden="true">←</div><div class="is{' on' if now else ''}"><h3>עכשיו</h3>{state(now)}</div>
<div class="prize">{prize}</div></div>
<ul class="log">{log}</ul></section>"""


def decision_section(memory, preferred):
    tip = advice(memory, preferred)
    body = "".join(
        f"<p class='ask'>{e(q['text'])}</p><ol>{''.join('<li>' + e(o['label']) + '</li>' for o in q['options'])}</ol>"
        for q in open_questions(memory))
    if memory["draft"]["status"] == "ready":
        body += (f"<details><summary>הנוסח של הפנייה (לא נשלחה)</summary>"
                 f"<p class='letter'>{e(memory['draft']['text'])}</p></details>")
    body = (body + "<p class='note'>עונים לסוכן בשיחה, במילים שלך.</p>" if body
            else "<p class='ask'>כלום. אין החלטות פתוחות.</p>")
    page = f"<section class=\"decide{'' if tip else ' tall'}\"><h2>מחכה להחלטה שלך</h2>{body}</section>"
    if tip:
        page += (f"<section class='tip'><h2>המלצה של הסוכן</h2><p class='ask'>{e(tip[0])}</p><p>{e(tip[1])}</p>"
                 "<p class='note'>זו המלצה ולא עובדה. ההחלטה שלך.</p></section>")
    return page


def seats_section(memory, previous, changed, course, request):
    old_seats, now = (previous or {}).get("seats") or {}, memory["registration"]

    def news(key, free):
        old = old_seats.get(key)
        if old is None or bool(old) == bool(free):
            return "יש מקום" if free else "מלאה"
        return "<b>התפנה מקום</b>" if free else "<b>התמלאה</b>"

    rows = ""
    if course["lecture"]:
        free = course["lecture"]["free"]
        rows += (f"<tr><th>הרצאה</th><td>{e(slot(course['lecture']))}</td><td>{news('lecture', free)}</td>"
                 f"<td>{'' if free or now else 'בלי מקום בהרצאה אי אפשר להירשם'}</td></tr>")
    for key, group in course["groups"].items():
        kind, reasons = classify(group, request)
        mine = same_group(now, group)
        fit = FIT_LABELS[kind]
        if kind != "conflict" and undecided_constraint(group, request):
            fit = "עוד לא ידוע, חסר פרט בבקשה"
        fit = "הקבוצה שלך" if mine else fit + (" (המועדפת)" if key == request.get("preferred_group") else "")
        rows += (f"<tr class='{'mine' if mine else kind}'><th>{e(group_label(group))}</th><td>{e(slot(group))}</td>"
                 f"<td>{'<b>נתפס בשבילך</b>' if mine and changed else news(key, group['free'])}</td>"
                 f"<td>{e(fit)}{'<small>' + e('; '.join(reasons)) + '</small>' if reasons else ''}</td></tr>")
    return (f"<section class='seats'><h2>מה השתנה בקבוצות</h2><table><tr><th>קבוצה</th><th>מתי</th>"
            f"<th>מאז הסיכום הקודם</th><th>התאמה</th></tr>{rows}</table></section>")


def week_section(memory, course, request):
    items = week(memory["registration"], course, request)

    def hour(text):
        return int(text[:2]) + int(text[3:]) / 60

    first = min([8, *(int(hour(i["start"])) for i in items)])
    last = max([20, *(ceil(hour(i["end"])) for i in items)])
    days = DAYS[:max([5, *(DAYS.index(i["day"]) + 1 for i in items)])]
    cells = "".join(f"<h3 style='grid-column:{n + 2}'>{d}</h3>" for n, d in enumerate(days))
    cells += "".join(f"<i style='grid-row:{(h - first) * 2 + 2}'>{h:02}:00</i>" for h in range(first, last, 2))
    for i in items:
        busy = i["kind"] == "אילוץ"
        rows = "/".join(str(round((hour(i[edge]) - first) * 2) + 2) for edge in ("start", "end"))
        cells += (f"<div class='slot{' busy' if busy else ''}' style='grid-column:{days.index(i['day']) + 2};grid-row:{rows}'>"
                  f"<b>{e(i['title'] if busy else i['kind'].split(',')[0])}</b><span>{i['start']}-{i['end']}</span></div>")
    title = next((i["title"] for i in items if i["kind"] != "אילוץ"), None)
    key = f"<i></i>{e(title)}" if title else "עוד אין שיעורים, כי אין רישום."
    return (f"<section class='week'><h2>הלוז השבועי</h2><p class='key'>{key}<i class='busy'></i>האילוצים שלך</p>"
            f"<div class='grid' style='grid-template:28px repeat({(last - first) * 2},15px)/48px repeat({len(days)},1fr)'>"
            f"{cells}</div></section>")


def render(memory, request, date, time, course=None, problem="", note=""):
    previous, now = last_summary_before(memory, date), memory["registration"]
    before = (previous or {}).get("registration")
    changed = bool(before or now) and not same_group(before, now)
    preferred = group_label({"group": request["preferred_group"]}) if request.get("preferred_group") else ""
    done = [x["text"] if x["date"] == date else f"{day(x['date'])}: {x['text']}" for x in events_for(memory, date)]
    if not done:
        done = ["בדקתי את הקורס. לא נדרשה פעולה." if course else "לא בדקתי מקומות."]
    title, steps = plan(memory, date)
    name = course["name"] if course else request.get("course_name") or request.get("category") or ""
    number = (course or {}).get("id") or ""
    facts = (seats_section(memory, previous, changed, course, request) + week_section(memory, course, request) if course
             else f"<section class='wide'><h2>מה השתנה בקבוצות</h2><p>{e(problem)}</p></section>")
    return f"""<!DOCTYPE html>
<html lang="he" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="60">
<title>צייד הקורסים: מסך המעקב</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Karantina:wght@400;700&family=Rubik:wght@400;500;700&display=swap">
<style>{CSS}</style></head><body>
<header><div class="who">{place("hunter_caught" if now else "hunter", 210)}</div><div><h1>{headline(memory, previous, changed)}</h1>
<p>{e(name)}{' · ' + e(number) if number else ''}</p></div>
<div class="when">{f"<p class='badge'>{e(note)}</p>" if note else ''}<p>עודכן לאחרונה</p><b>{day(date)}, {time}</b></div></header>
<main>
{change_section(memory, previous, changed)}
{decision_section(memory, preferred)}
<section class="did"><h2>מה עשיתי היום</h2>{bullets(done)}</section>
<section class="next"><h2>{title}</h2>{bullets(steps)}</section>
{facts}
</main></body></html>
"""


def write(hunt, note=""):
    """Draw the screen from the saved memory and the seats as they are right now. Return its path."""
    code, data = hunt.look()
    date = data.get("system_date") or hunt.today or hunt.now.date().isoformat()
    problem = ("מערכת הרישום לא ענתה, ולכן אין מידע עדכני על המקומות. הרישום שמופיע כאן הוא מהזיכרון." if code == 3
               else "עוד אין קורס לבדוק. צריך קודם תשובה לשאלה הפתוחה.")
    path = hunt.home / "dashboard.html"
    write_atomic(path, render(hunt.memory, hunt.request, date, f"{hunt.now:%H:%M}",
                              data["course"] if code == 0 else None, problem, note))
    return path


CSS = """
:root{--ink:#10243E;--yellow:#FFD233;--coral:#FF5C39;--teal:#12B5A6;--sky:#CDEBFF;--pale:#EEF8FF;--light:#FBFDFF;--soft:#40546E}
*{box-sizing:border-box;margin:0}
body{background:var(--pale);color:var(--ink);font:17px/1.5 Rubik,'Segoe UI',Arial,sans-serif;padding:24px;max-width:1360px;margin:auto}
h1,h2,.is b,.was b{font-family:Karantina,'Segoe UI',Arial,sans-serif;font-weight:700;line-height:1}
h2{font-size:38px;margin-bottom:12px}h3{font-size:15px;font-weight:500}
header{background:var(--yellow);border:4px solid var(--ink);border-radius:28px;display:flex;align-items:flex-end;gap:28px;padding:20px 32px 0;margin-bottom:20px}
.who{height:178px;overflow:hidden}header h1{font-size:104px}header>div:nth-child(2){padding-bottom:24px}
header p{font-size:20px}.when{margin-inline-start:auto;text-align:left;padding-bottom:28px}.when p{font-size:16px}.when b{font-size:24px}
.when .badge{background:var(--ink);color:var(--light);border-radius:99px;padding:4px 14px;margin-bottom:14px}
main{display:grid;grid-template-columns:repeat(12,1fr);gap:20px}
section{background:var(--light);border:4px solid var(--ink);border-radius:24px;padding:22px 26px}
.change{grid-column:span 7;grid-row:span 2}.decide{grid-column:span 5;background:var(--yellow)}
.decide.tall{grid-row:span 2}.tip{grid-column:span 5;background:transparent;border-style:dashed}.did,.next{grid-column:span 6}
.did{background:var(--light)}.next{background:var(--sky)}.seats{grid-column:span 7}.week{grid-column:span 5}.wide{grid-column:1/-1}
.swap{display:flex;align-items:stretch;gap:16px}.swap>div{border-radius:18px;padding:16px 20px;display:flex;flex-direction:column}
.was{background:var(--pale);flex:1}.is{background:var(--pale);flex:1.3}.is.on{background:var(--teal)}
.was b{font-size:44px}.is b{font-size:64px}.is span{font-size:20px;font-weight:500}
.swap .arrow{font-size:48px;padding:0;justify-content:center}.swap .prize{padding:0;justify-content:flex-end}
.log{list-style:none;padding:0;margin-top:20px;border-top:3px solid var(--ink)}
.log li{display:flex;gap:18px;padding:9px 0;border-bottom:1px solid #10243E33}.log b{min-width:56px}
.log .hit span{font-weight:500}.log .hit b{background:var(--teal);border-radius:8px;text-align:center}
.ask{font-size:20px;font-weight:500;margin-bottom:6px}ol,ul{padding-inline-start:24px}ol li{font-weight:500}
details{margin-top:12px}summary{cursor:pointer;font-weight:500}.letter{white-space:pre-line;background:var(--light);border-radius:14px;padding:12px 16px;margin-top:8px;font-size:15px}
.note{color:var(--soft);font-size:15px;margin-top:10px}.decide .note{color:var(--ink)}
bdi{white-space:nowrap}table{width:100%;border-collapse:collapse}th,td{text-align:right;padding:9px 8px;border-bottom:1px solid #10243E33;vertical-align:top}
tr:first-child th{font-size:15px;font-weight:500;color:var(--soft)}td small{display:block;color:var(--soft);font-size:14px}
tr.mine{background:var(--teal)}tr.conflict th,tr.conflict td{color:var(--soft)}
.grid{display:grid;gap:0 5px}
.grid h3{grid-row:1;text-align:center}.grid i{grid-column:1;font-style:normal;font-size:13px;line-height:1;color:var(--soft)}
.slot{background:var(--teal);border-radius:9px;padding:6px 5px;font-size:12.5px;line-height:1.25;overflow:hidden}
.slot b{display:block;font-weight:700;font-size:14px}.slot span{white-space:nowrap}.key{font-size:15px;margin-bottom:10px}.key i{display:inline-block;width:14px;height:14px;border-radius:4px;background:var(--teal);margin-inline-end:6px;vertical-align:-2px}.key i.busy{background:var(--sky);margin-inline-start:18px}.slot.busy{background:var(--sky)}
@media(max-width:900px){section{grid-column:1/-1!important}header{flex-wrap:wrap}header h1{font-size:72px}.when{margin:0;text-align:right}.prize{display:none!important}}
"""
