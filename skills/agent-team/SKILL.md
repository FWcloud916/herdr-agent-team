---
name: agent-team
description: >-
  Run a three-level team of coding agents in herdr. This session is the
  dispatcher: it proposes tickets, opens one tab per ticket and starts that
  ticket's manager agent there. Each manager opens a dev agent and a review
  agent as panes in its own tab, tracks them, relays the user's decisions and
  asks before deploys. Agents run in auto mode with ask / deny checkpoints;
  background watchers wake the dispatcher and the managers and send desktop
  notifications. Only the user answers a permission prompt. Per-project
  workflows (ticket ids, prompts, extra permission rules, deploy command) come
  from .agent-team/config.toml. Needs HERDR_ENV=1.
when_to_use: >-
  When the user asks for an agent team in herdr: "agent team", "dispatch
  agents", "work on these tickets in parallel", "open a manager for ticket X",
  "how are the agents doing", "close the team for today", "reopen ticket X",
  "bring back the agents". Also `manage <id> <job>`, which the dispatcher
  sends to a ticket manager. Not for doing one ticket in this session.
argument-hint: "[<ticket-id> … | status | pause | reopen [<id> …] | manage <id> <job>]"
allowed-tools:
  - Bash(herdr workspace list *)
  - Bash(herdr tab list *)
  - Bash(herdr agent list)
  - Bash(herdr agent list *)
  - Bash(herdr agent get *)
  - Bash(herdr agent read *)
  - Bash(herdr pane read *)
  - Bash(herdr pane layout *)
  - Bash(uv run ${CLAUDE_SKILL_DIR}/scripts/team.py *)
---

# Agent team in herdr — dispatcher

```
dispatcher (this session, its own tab)
 └─ tab "<KEY> <slug>"          one per ticket
     ├─ <key>-mgr     left       ticket manager: dispatches, tracks, relays, asks before deploys
     ├─ <key>-dev     right top  plans and implements, opens the merge / pull request
     └─ <key>-review  right below reviews the change, writes a local report (after the MR / PR opens)
```

**`manage <id> <job>`** in the arguments → you are that ticket's manager: follow
[`references/manager.md`](references/manager.md), not this file. Anything else → you are the
**dispatcher**.

- `<SD>` below is this skill's directory: `${CLAUDE_SKILL_DIR}`.
- Every helper call is `uv run <SD>/scripts/team.py <command>`
  ([`references/commands.md`](references/commands.md)). Run it from the workspace (or a directory
  below it): it finds `.agent-team/config.toml` by walking up from the current directory, and the
  ticket prefix the watcher looks for comes from there. Its output names the config it used.
- Project setup (`.agent-team/config.toml`): [`references/config.md`](references/config.md).
- Ask the user with `AskUserQuestion` in Claude Code, or in plain text in other agents.

---

## Rules (every level)

1. **Only inside herdr.** First run `test "${HERDR_ENV:-}" = 1`. If it fails, say this session is
   not in herdr and stop.
2. **Dispatcher and managers do not do the work.** No code edits, no commits, no writes to the
   code host or issue tracker. The managers' settings deny them.
3. **Only the user answers prompts.** Report a `blocked` agent. No level answers another agent's
   permission prompt or question; the user answers in that pane. All agents run in auto mode:
   routine work goes through, pushes and code-host / tracker writes stop at ask rules, and
   destructive git commands are denied ([commands §Permissions](references/commands.md#permissions)).
4. **Opening a ticket is the user's call.** Show which tickets you will open and ask. After the
   user agrees, that ticket's manager opens its panes and sends their prompts without asking
   again. Deploys and closing tabs or panes are asked every time.
5. **No limit on tickets.** Open as many tabs as the user approves; each ticket has one dev agent.
6. **Touch only what the team created.** Reuse a tab with the same label. Never close the user's
   own tabs, never run `herdr server stop`. Always pass `--no-focus`.
7. **One branch per ticket**; no `herdr worktree`. The review agent reads that branch without
   checking it out.
8. **State the problem before you ask.** Every question to the user gives the problem, the
   decision and what each option leads to, one question per ticket, so it can be answered without
   the earlier conversation. Format: [`references/questions.md`](references/questions.md).

---

## Step 0 — Survey

1. `test "${HERDR_ENV:-}" = 1` (Rule 1).
2. `uv run <SD>/scripts/team.py config`: workspace, ticket prefix, language, jobs, warnings. Reply
   in the configured `language`. Show any `WARN:` line to the user.
3. Current team: `herdr tab list --workspace "$HERDR_WORKSPACE_ID"` and `herdr agent list`.
   Agents named `<prefix><id>-mgr|dev|review` belong to the team.
4. Closed earlier: `uv run <SD>/scripts/team.py roster`. Tell the user which tickets have
   `reopenable` agents; when they want one back, use [Reopen](#reopen-tickets), not Step 2.
5. Work available: what the user named. If `ticket_info` is set, use it to read each ticket.

## Step 1 — Propose

Per ticket: the job (`develop`, `review` or a job from the config), the tab label
(`team.py names <id> --slug <slug>`), and the agent kind (Claude unless the user names another
`herdr agent` kind). Say in one sentence what each ticket is about, then ask the user to approve or
change the list (Rule 8).

## Step 2 — Open the ticket tabs

For each approved ticket ([commands §Open a ticket tab](references/commands.md#open-a-ticket-tab)):

1. Find or create the tab.
2. Start `<key>-mgr` in the tab's root pane with `team.py launch-args manager <id>`.
3. Send `team.py prompt manager id=<id> slug=<slug> job=<job> details="<what the user asked>"`.
4. `team.py record <id> --job <job>`: saves the agent's session id, so it can be reopened later.

Report the tabs. Then start the watcher (Step 3).

## Step 3 — Track the managers (proactive)

Run the watcher in the background (Claude Code: Bash with `run_in_background`). It watches only
the managers; each manager watches its own dev and review agents:

```bash
uv run <SD>/scripts/team.py watch --role manager
```

It exits when there is something to report, and Claude Code wakes you. Report progress in one or two
sentences; a question takes as much as Rule 8 needs. Then start it again (one watcher at a time):

| `event` | Do |
|---|---|
| `blocked` | `herdr agent read <key>-mgr --source visible` → pass the question to the user in the Rule 8 format, filling in what is missing; they answer in that tab |
| `finished` | read the manager's last reply (`herdr agent read <key>-mgr --source recent-unwrapped --lines 60`); pass on what needs the user (a decision, a deploy question, `READY TO CLOSE`) in the Rule 8 format; otherwise its `STATUS:` line |
| `gone` | say which manager ended; ask whether to reopen it if the ticket is not done |
| `summary` | one line per working manager: its last `STATUS:` line |
| `no_agents` | no ticket is open — say so and stop watching |
| `timeout` | start it again if a manager still works |
| `{"error": …}` | report it; do not restart until the user says so |

Each watcher sends desktop notifications for its own agents, so the user hears about each agent once.

## Step 4 — Close a ticket

When a manager replies `READY TO CLOSE: <id>`, say what was finished and that closing
ends every agent in the tab, ask the user, then:

1. `team.py record <id>` (the last session ids)
2. `herdr tab close <tab_id>`
3. `team.py record <id> --finished`: the ticket is no longer offered for reopening. Its
   conversations stay recorded.

## Pause the team

The user wants to close the agents and continue later ("close the team for today"):

1. `team.py record <id>` for every open ticket. If it lists `no_session` agents, say that these
   cannot be reopened with their conversation.
2. Show the tickets and name every agent that is `working` or `blocked`: closing interrupts its
   turn. Ask once which tickets to close (Rule 8).
3. Stop your watcher, then `herdr tab close <tab_id>` for each agreed ticket. Do **not** use
   `--finished`.
4. Say which tickets can be reopened.

## Reopen tickets

1. `team.py roster` (or `roster <id>`). List the tickets with `reopenable` agents, and for `lost`
   agents the `reason`. Ask which to reopen. A `finished` ticket is reopened only when the user
   names it: `launch-args --resume` works for it too.
2. For each, follow [commands §Reopen a ticket](references/commands.md#reopen-a-ticket): new tab,
   manager with its old conversation, `manager-resume` prompt. The manager reopens its own panes.
3. Never start a new agent in place of a `lost` one without asking: say why the conversation cannot
   be reopened, and that a new agent starts without what the old one knew.
4. Start the watcher (Step 3).

---

## See also

- [`references/manager.md`](references/manager.md) — the ticket manager's steps
- [`references/questions.md`](references/questions.md) — how to ask the user for a decision
- [`references/commands.md`](references/commands.md) — names, layout, permissions, herdr commands, watcher
- [`references/config.md`](references/config.md) — `.agent-team/config.toml` and prompt templates
- herdr's own skill (`herdr`) — the general herdr CLI
