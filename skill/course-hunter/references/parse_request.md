# Turning a request into request.json

```json
{
  "course_id": "20417",
  "course_name": "מבוא ללמידת מכונה",
  "category": null,
  "preferred_group": "01",
  "hard_constraints": [
    {"label": "עבודה", "day": "שלישי", "start": "14:00", "end": "20:00"}
  ],
  "preferences": [
    {"type": "not_before", "time": "09:00"}
  ],
  "auto_register": true,
  "search_until": null,
  "student_name": null,
  "unclear": []
}
```

## What to look for

The student wants either **one specific course** or **any course in a category**. Fill in one of the two:

- Specific course: `course_id`, `course_name`, or both. Either one is enough. Do not ask for the number when there is a name.
- Category ("קורס ספורט כלשהו", "לא משנה איזה קורס ספורט"): `category`, with `course_id` and `course_name` left `null`. Do not ask for a number or a name.
- "יוגה" or "קורס הספורט יוגה" is a specific course: use `course_name` and leave `category` `null`.
- Neither: leave all three `null`. The engine asks.

## Fields

- `course_id`: text, as the student wrote it. `null` if not given. Never fill in a number yourself: the engine finds it from the name, and asks if several courses fit or none does.
- `course_name`: as the student wrote it, even if shortened. `null` if not mentioned.
- `category`: as the student wrote it, for example `ספורט`.
- `preferred_group`: a group number in a specific course. `null` if not mentioned, and always `null` in a category.
- `hard_constraints`: hours the student cannot attend. `[]` only if the student said there are none. `null` if they did not mention any: the engine will ask.
- `preferences`: things the student would rather avoid but can give up. Types: `not_before` and `not_after` with `time`, `avoid_day` with `day`, and in a category `course` with `name` ("ספורט, עדיף יוגה"): any other course then needs approval first. `[]` if none were mentioned.
- `auto_register`: `true` only if the student clearly allowed registering without asking each time. `false` if they refused. `null` if not mentioned.
- `search_until`: a date `YYYY-MM-DD`, or `null` for the end of the registration period.
- `student_name`: only if the student gave it, to sign the message to the secretary. Do not ask for it.
- `unclear`: one Hebrew question for each thing that has two possible meanings. Any entry here stops registration until it is settled.

Days are `ראשון` to `שבת`. Times are `HH:MM`, 24 hours.

## Rules

- "לא יכולה", "עובדת", "יש לי קורס" are hard constraints. "מעדיפה", "עדיף", "לא בא לי" are preferences. If you cannot tell, treat it as a hard constraint and add a question to `unclear`.
- An incomplete constraint ("עובדת בשלישי") keeps what is known and leaves the other fields out. The engine asks for the hours. Do not invent them.
- "מ-16:00 בשלישי" with no end means the rest of the day: use `end` = `23:59`, and tell the student.
- Two requests for the same course that disagree: keep the earlier one and add a question to `unclear`.
- When the student answers a question about the request, update the matching field and remove the entry from `unclear`.
