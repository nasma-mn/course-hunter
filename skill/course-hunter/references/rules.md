# Rules (from the SOP)

The engine enforces all of these. Read this to explain a decision to the student.

## Does a group fit?

| Result | Meaning | Action |
|---|---|---|
| `conflict` | overlaps a hard constraint, even partly | never register, say why |
| `partial` | no overlap, but misses a preference | ask before registering |
| `match` | meets every constraint and preference | register at once, then notify |

- A seat is needed in the lecture **and** in the group.
- In a category, all the groups of all its courses are compared together, and the agent registers to **one** course. A course with no lecture needs only a seat in the group.
- A course name must fit exactly one course. If several fit, or none does, the engine asks and does not register.
- Touching hours do not overlap: a group that ends at 14:00 is fine with work that starts at 14:00.
- Order between fitting groups: the preferred one, then the one with more free seats, then the lower number.
- If someone else took the seat first, the attempt is logged and tried again whenever a seat opens. There is no limit.

## Status

| Status | Meaning |
|---|---|
| `searching` | not registered, looking |
| `awaiting_answer` | registered, waiting for keep / keep searching / cancel |
| `registered_searching` | registered, still watching the preferred group |
| `paused` | will not register until the student answers |
| `done` | finished: `success`, `failure` or `stopped` |

## Changing the request after registering

When `request.json` changes, the choices in the open question are refreshed on the next run. The student may also ask at any time to move to another group: `switch` does it in one step if there is a seat and no clash, also to another course of the same category.

## Counting

- Days without a fitting seat are counted once a day, by the daily run only. A day with only `conflict` or `partial` groups counts. A day the system was unavailable does not.
- After 2 such days in a row, one draft to the secretary is prepared. It is sent only on approval. In this version "sent" means saved to `outbox/`.
- Reminders: one per open question per day, up to 3. After that the question stays open in the summary without a reminder.

## The daily summary

One file per date in `reports/`. It opens with the registration in the previous summary next to the registration now, and everything that happened in between, including changes the quick check made. Another run on the same day updates the same file.

## When memory and the system disagree

The system is right. Memory is corrected and the gap is reported. If a registration disappeared, the task pauses and asks before looking again.
