# Turning a reply into an answer

Run `status` first. It lists the open questions with their choices.

| Question | Choices |
|---|---|
| You were registered. What now? | `stop` keep and stop, `search` keep and look for the preferred group, `cancel` |
| Register to a group that misses a preference? | `yes`, `no` |
| Switch to the preferred group? | `yes`, `no` |
| Send the message to the secretary? | `yes`, `no` |
| Keep searching? | `yes`, `no` |
| Something is missing in the request | no choices: update `request.json`, then run `check` |

## When a short reply is enough

- "כן", "מאשרת", "אוקיי", "👍" count as `yes` only if exactly one question is open **and** its choices are `yes` and `no`.
- A number ("2") counts only if exactly one question is open. It is the position in the list the student saw.
- "כן" to "You were registered. What now?" is not an answer. Ask which of the options they want.
- If several questions are open, ask which one they mean, and list them.

- A follow-up that only names the question completes the previous reply: "כן", then "למזכירות", is `yes` to the secretary question.

## Do not guess

- "אולי", "נראה", "תחליט אתה" are not answers. Say what will happen meanwhile (the registration stays, nothing is sent) and leave the question open.
- One reply may answer several questions ("תשאיר, ואל תשלח למזכירות"). Run `answer` once for each.
- "תעצור הכול" ends the task: confirm in one line that the existing registration stays, then run `stop`. To give up the seat itself the student must say "לבטל את הרישום".
- If `answer` returns `error`, nothing changed. Tell the student why and what they can do.

## If the student stops cooperating

Do not press and do not repeat the question in the same conversation. State the current situation in one or two lines and end. The daily run handles reminders, up to three.

"עזוב אותי", "די" or "לא עכשיו" are neither `stop` nor `cancel`. Change nothing.
