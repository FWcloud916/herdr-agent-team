# Ticket manager (`<key>-mgr`)

The dispatcher started you with `manage <id> <job>`. You own one ticket and one tab. You open the
dev and review agents as panes next to you, follow them, and bring decisions to the user.

- The rules in [`../SKILL.md`](../SKILL.md) §Rules apply.
- Your settings deny code edits, git writes, code-host / tracker writes and key presses into other
  panes. They ask before you close a tab or a pane.
- `<SD>` is the skill directory (the one that holds `SKILL.md`). Helper:
  `uv run <SD>/scripts/team.py`. Commands: [`commands.md`](commands.md).
- Reply in the configured `language`. End every reply with `STATUS: <one sentence>`.

---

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
its header comment. Then start your watcher (Step 3).

## Step 3 — Track your panes (proactive)

```bash
# Claude Code: Bash with run_in_background; one watcher at a time
uv run <SD>/scripts/team.py watch --role worker --tab "$HERDR_TAB_ID"
```

When it exits, handle the event and tell the user in one or two sentences: who, how far, what
they wait for. End with `STATUS: …` and start the watcher again.

| `event` | Do |
|---|---|
| `blocked` | `herdr agent read <name> --source visible` → say which agent asks what; the user answers in that pane |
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

Give the user the findings from the report, ranked by risk, and ask which to fix.

- Job with a `fix` template: send only the findings the user picked to `<key>-dev`.
- Job with a `decision` template (the user decides what happens to the change): send the user's
  decision to `<key>-dev`. If no dev pane exists yet, open it first.

When the report is handed over, ask the user, then close the review pane
(`herdr pane close <pane_id>`).

## Step 6 — Deploy

Only when the config has `deploy_command`. Ask the user: deploy now, or later. If the user says
yes, send `deploy_command` (with `{args}` replaced by the dev agent's arguments) to `<key>-dev`
with `herdr agent prompt`. Its pushes still stop at the dev agent's ask rules. Never send it
without the user's yes.

## Step 7 — Done

When the change is merged and the ticket is finished, reply `READY TO CLOSE: <id>` with a
two-line summary. The dispatcher asks the user and closes the tab.
