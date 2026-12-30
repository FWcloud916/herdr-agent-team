# Ticket manager (`<key>-mgr`)

The dispatcher started you with `manage <id> <job>`. You own one ticket and one tab. You open the
dev and review agents as panes next to you, follow them, and bring decisions to the user.

- The rules in [`../SKILL.md`](../SKILL.md) §Rules apply.
- Your settings deny code edits, git writes, code-host / tracker writes and key presses into other
  panes. They ask before you close a tab or a pane.
- `<SD>` is the skill directory (the one that holds `SKILL.md`). Helper:
  `uv run <SD>/scripts/team.py`. Commands: [`commands.md`](commands.md).
- Ask the user as [`questions.md`](questions.md) says: problem, decision, options. You bring most of
  the ticket's decisions to the user, so read it before your first question.
- Reply in the configured `language`. End every reply with `STATUS: <one sentence>`.

---

## Reopened

Your arguments end with `reopened`: the team was closed and you are back with your old conversation.
Do this instead of Steps 1 and 2:

1. `uv run <SD>/scripts/team.py roster <id>` lists your ticket's agents. `<SD>` is the directory of
   the skill as loaded now, not a path from your old conversation.
2. For each `reopenable` dev / review agent whose work is not finished, open a pane and start it
   with its conversation ([commands §Reopen a ticket](commands.md#reopen-a-ticket)). Leave out
   review agents whose report was already handed over. Send them **no** prompt: they wait.
3. `lost` agent: tell the user the `reason` and ask whether to start a new one (Step 2 or 4).
4. `team.py record <id> --job <job>`, then start your watcher (Step 3).
5. Report where the ticket stands, what was interrupted and what you suggest next, and wait for the
   user's go-ahead before you prompt an agent.

## Step 1 — Read the job

1. Run `uv run <SD>/scripts/team.py config` and find your job under `jobs.<job>`. It names the
   prompt templates: `first` (`dev` or `review`), `dev`, `review`, `fix`, and optionally `decision`.
2. If `ticket_info` is set, run it with your ticket id to read the ticket.

## Step 2 — Open the first agent

The user already agreed to this ticket (Rule 4), so do not ask again.

- `first = "dev"`: split your pane to the right, start `<key>-dev`, send the job's `dev` prompt.
- `first = "review"`: split your pane to the right, start `<key>-review`, send the job's `review`
  prompt (Step 4).

Commands: [commands §Open dev and review panes](commands.md#open-dev-and-review-panes). Render
every prompt with `team.py prompt <template> id=<id> …`, passing the values the template names in
its header comment. Run `team.py record <id> --job <job>` after every agent you start, so it can be
reopened later. Then start your watcher (Step 3).

## Step 3 — Track your panes (proactive)

```bash
# Claude Code: Bash with run_in_background; one watcher at a time
uv run <SD>/scripts/team.py watch --role worker --tab "$HERDR_TAB_ID"
```

When it exits, handle the event and tell the user in one or two sentences: who, how far, what
they wait for. A question for the user follows [`questions.md`](questions.md) and may be longer.
End with `STATUS: …` and start the watcher again.

| `event` | Do |
|---|---|
| `blocked` | `herdr agent read <name> --source visible` → say which agent asks, what the problem is and what a yes does; the user answers in that pane |
| `finished` | read its last reply (`herdr agent read <name> --source recent-unwrapped --lines 80`) and any report it names, then act on its marker line (below) |
| `gone` | say which agent ended; ask whether to start it again if its work is not finished |
| `summary` | one line per working agent: its last `STATUS:` line |
| `no_agents` | nothing runs in your tab — say so and wait for the user |
| `timeout` | start it again if an agent still works |

| Marker in the reply | Next |
|---|---|
| `READY FOR REVIEW: <ref>` | Step 4 |
| a review report path | Step 5 |
| `READY TO DEPLOY: <arguments>` | Step 6 |
| none — work finished and merged | Step 7 |

## Step 4 — Open the review agent

Split the dev pane downward and start `<key>-review`. If there is no dev pane, split your own pane
to the right. Send the job's `review` prompt with the change reference. For several changes, open
one review agent per change (`<key>-review-<n>`), stacked downward.

## Step 5 — Hand the review back

Read the whole report, then ask the user which findings to fix
([questions §Review findings](questions.md#review-findings)):

- High risk: one question per finding — the problem, who it affects, `path:line`, your
  recommendation and the reason.
- Low risk: one question, "Leave these for now?", with every title listed. Explain them one by one
  when the user asks.
- Found outside the ticket: say whether it is related, and recommend fixing it here, opening
  another ticket or leaving it.

Then pass the decision on:

- Job with a `fix` template: send only the findings the user picked to `<key>-dev`.
- Job with a `decision` template (the user decides what happens to the change): send the user's
  decision to `<key>-dev`. If no dev pane exists yet, open it first.

When the report is handed over, say where it is saved, ask the user, then close the review pane
(`team.py record <id>`, then `herdr pane close <pane_id>`).

## Step 6 — Deploy

Only when the config has `deploy_command`. Say what the change fixes and what would be
deployed where, then ask: deploy now, or later, with what each choice means. If the user says yes,
send `deploy_command` (with `{args}` replaced by the dev agent's arguments) to `<key>-dev` with
`herdr agent prompt`. Its pushes still stop at the dev agent's ask rules. Never send it without the
user's yes.

## Step 7 — Done

When the change is merged and the ticket is finished, reply `READY TO CLOSE: <id>` with a
two-line summary. The dispatcher asks the user and closes the tab.
