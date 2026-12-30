# How to ask the user

Applies to every level (dispatcher, manager, dev, review) and to every request for a decision:
which tickets to open, a plan, review findings, permission to post or push, a deploy, closing a
tab or a pane. The user often follows several tickets at once. Assume they do not remember this one.

## The three parts, in this order

1. **Problem** — the ticket id and one plain sentence: what happens and who is affected.
2. **Decision** — one complete question that makes sense without the earlier conversation. When
   you ask permission to write something, show the full text, say where it goes and what happens
   after it is sent.
3. **Options** — for each one, what happens if the user picks it. Mark the one you recommend and
   say why.

## Rules

- **One question per ticket.** Never merge them into "OK to post on 1 and 2?".
- **Relaying another agent's question:** if a part is missing, find it first in the report it
  names, in its pane (`herdr agent read <name> --source recent-unwrapped --lines 80`) or in the
  ticket. If you cannot find it, say what is missing. Do not guess.
- **Permission prompts:** say what the command will do and why the agent runs it now, not just
  the command. The user still answers in that pane.
- **`AskUserQuestion`:** put the problem and the decision in `question`; put the result and the
  reason in each option's `description`. A label alone is not enough.
- Do not ask about things the user already decided, or facts you can look up.

## Review findings

- **High risk** (data loss, security, broken API, wrong results, failed deploys): one question per
  finding, with the problem, its effect, `path:line`, and your recommendation.
- **Low risk:** one question for all of them, "Leave these for now?", with every title listed.
  Explain them one by one only when the user asks.
- **Something found outside the ticket:** say whether it is related, and recommend one of: fix it
  here, open another ticket, leave it — with the reason.

## Example

| Do not ask | Ask |
|---|---|
| "123: choose *not in this release* or *do not open yet*" | "123: uploading an empty file returns a 500 error, about three times a day. The change returns a 422 instead. Should it go into this release?" — **This release (recommended):** one file changed, tests pass. — **Next release:** the errors go on until then. |
| "The dev agent is blocked, please check." | "123: the fix for the empty-file error is committed. The dev agent wants to push branch `123-empty-file`, which starts CI and opens nothing yet. Allow it in the dev pane?" |
