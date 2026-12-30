# Names, layout, permissions and commands

Used by [`../SKILL.md`](../SKILL.md) (dispatcher) and [`manager.md`](manager.md) (ticket manager).
`<SD>` is the skill directory; `team.py` means `uv run <SD>/scripts/team.py`.

## Names

| Role | Agent name | Where |
|---|---|---|
| dispatcher | — | the user's own session and tab |
| ticket manager | `<key>-mgr` | tab `<KEY> <slug>`, root pane (left) |
| dev | `<key>-dev` | same tab, right of the manager |
| review | `<key>-review` (several: `<key>-review-<n>`) | same tab, below the dev pane |

- `<key>` is the config's `prefix` plus the ticket id, lowercase letters and digits only
  (`team.py names 123` → `t123`). The watcher recognises only these names.
- `<slug>`: 2–4 lowercase ASCII words from the ticket title, joined with `-`.
- `team.py names <id> --slug <slug>` prints every name and the tab label.
- Before creating a tab, look for its label in `herdr tab list` and reuse it. If an agent already
  runs under a name, prompt it instead of starting a second one.

## Layout

```
┌──────────────┬─────────────────────┐
│              │ <key>-dev           │
│ <key>-mgr    │  (tests / servers:  │
│  (≈40 %)     │   split it down)    │
│              ├─────────────────────┤
│              │ <key>-review        │
└──────────────┴─────────────────────┘
```

On a narrow terminal, `herdr pane zoom <pane_id> --toggle` shows one pane at full size.

## Permissions

Every agent starts in **auto mode**: a classifier approves routine actions without prompting.
`ask` and `deny` rules in the role's settings are checked before the classifier, so they still
apply. `team.py launch-args <role> <id>` prints the arguments. It merges the built-in settings
file with the config's extra file for that role into one file under
`~/.local/state/herdr-agent-team/settings/`.

| Role | Built-in file | What it does |
|---|---|---|
| manager | [`../settings/manager.json`](../settings/manager.json) | denies git writes, `gh` / `glab` writes, force push, `herdr agent send-keys` / `pane send-*`, `herdr server stop`, `herdr workspace close`; asks before `herdr tab close` / `pane close`; may not write files under the workspace |
| dev | [`../settings/dev.json`](../settings/dev.json) | asks before `git push` and `gh` / `glab` writes; denies force push, `git reset --hard`, `git branch -D`; `git commit` does not ask |
| review | [`../settings/review.json`](../settings/review.json) | denies every git, `gh` / `glab` and herdr write; may not write files under the workspace, so it writes reports to `report_dir` (outside the workspace) |

`--disallowedTools "Edit(//<workspace>/**)"` (`//` = absolute path) blocks file writes under the
workspace for the manager and review roles. Both `Write` and `Edit` are covered.

If an ask rule or the classifier blocks an action, the agent shows up as `blocked`. Report it;
never approve it for the user.

Another agent kind (for example `codex`): the settings files are Claude Code's. Start that kind
in its own asking (non-auto) mode, and keep the role's rules in its opening prompt.

## Open a ticket tab

Dispatcher. herdr commands return JSON, except `agent read` and `pane read`, which print the
pane text. Read ids from the response; never guess them.

```bash
team.py names <id> --slug <slug>                      # → key, manager, dev, review, tab
herdr tab list --workspace "$HERDR_WORKSPACE_ID"
herdr tab create --workspace "$HERDR_WORKSPACE_ID" --cwd <workspace> --label "<tab>" --no-focus
#   → .result.tab.tab_id, .result.root_pane.pane_id
team.py launch-args manager <id>                      # → the shell-quoted arguments
herdr agent start <key>-mgr --kind claude --pane <root_pane_id> --timeout 60000 -- <arguments>
team.py prompt manager id=<id> slug=<slug> job=<job> details="<…>" > /tmp/prompt.txt
herdr agent prompt <key>-mgr "$(cat /tmp/prompt.txt)"
```

## Open dev and review panes

Ticket manager, in its own tab only.

```bash
# dev: right of the manager; the manager keeps ≈40 %
herdr pane split --pane "$HERDR_PANE_ID" --direction right --ratio 0.4 --cwd <workspace> --no-focus
#   → .result.pane.pane_id
herdr agent start <key>-dev --kind claude --pane <dev_pane_id> --timeout 60000 -- <team.py launch-args dev <id>>
herdr agent prompt <key>-dev "<team.py prompt <dev template> …>"

# review: below the dev pane (no dev pane → split the manager's pane to the right)
herdr pane split --pane <dev_pane_id> --direction down --cwd <workspace> --no-focus
herdr agent start <key>-review --kind claude --pane <review_pane_id> --timeout 60000 -- <team.py launch-args review <id>>
herdr agent prompt <key>-review "<team.py prompt <review template> …>"
```

- `--ratio` is the share the original pane keeps. Check it with `herdr pane layout --pane
  "$HERDR_PANE_ID"`; use `herdr pane resize` if a pane is too narrow.
- If `agent start` fails because the new shell is not ready, wait a few seconds and retry once.
- `agent_prompt_stalled`: the agent did not react within 5 s. Read the pane
  (`herdr agent read <name> --source visible`) before you send anything else.
- A slash command sent with `herdr agent prompt` counts as typed input, so it also runs skills
  that set `disable-model-invocation: true` (tested with herdr 0.9.5).
- A workspace Claude Code has not seen before shows a "Trust this folder?" prompt on start, and the
  agent is `blocked`. Only the user answers it. Use a workspace the user already trusts.

## Roster

`team.py` keeps one JSON file per agent in `~/.local/state/herdr-agent-team/roster/<workspace>/`:
name, ticket key, role, kind, session id (and earlier ones, for example from before a `/clear`), the
directory the session started in, tab label, job, last seen.

| Command | Does |
|---|---|
| `team.py watch …` | updates the entries of all running team agents on every poll |
| `team.py record <id> [--job <job>]` | saves the ticket's running agents now, with tab label and job |
| `team.py record <id> --finished` | marks a ticket as done, after its tab is closed |
| `team.py roster [<id>]` | lists recorded agents by ticket, newest first |
| `team.py launch-args <role> <id> --resume <agent>` | the usual arguments plus `--resume <session id>` |

| `state` | Meaning |
|---|---|
| `open` | running now |
| `reopenable` | closed; its conversation can be continued |
| `lost` | closed and cannot be continued; `reason` says why |
| `finished` | the ticket was closed as done |

- Only Claude agents can be reopened.
- Claude Code deletes old conversations (`cleanupPeriodDays` in its settings); after that an agent
  is `lost`.
- An agent seen running again is no longer `finished`.

## Reopen a ticket

The dispatcher, after the user agrees. `cwd`, `tab` and `job` come from `team.py roster <id>`; start
each agent in its own recorded `cwd`, because Claude Code looks the conversation up by directory.
If `job` is empty, ask the user. `<slug>` is the tab label without the key.

```bash
herdr tab create --workspace "$HERDR_WORKSPACE_ID" --cwd <manager cwd> --label "<tab>" --no-focus
herdr agent start <key>-mgr --kind claude --pane <root_pane_id> --timeout 60000 -- <team.py launch-args manager <id> --resume <key>-mgr>
herdr agent prompt <key>-mgr "<team.py prompt manager-resume id=<id> slug=<slug> job=<job>>"
team.py record <id> --job <job>
```

The manager, for its dev and review agents: split the panes as in
[Open dev and review panes](#open-dev-and-review-panes) with `--cwd <agent cwd>`, start each with
`team.py launch-args <role> <id> --resume <agent name>`, and send no prompt.

If the manager is `lost` but dev is `reopenable`: after the user agrees, start a new manager as for a
new ticket, and say in `details` that it must follow "Reopened" for the other agents.

## Track

| Who | Command | Watches |
|---|---|---|
| dispatcher | `team.py watch --role manager` | every `<key>-mgr` |
| ticket manager | `team.py watch --role worker --tab "$HERDR_TAB_ID"` | `<key>-dev` and `<key>-review*` in its tab |

Run it in the background (Claude Code: Bash with `run_in_background`); the session wakes when it
exits. It polls `herdr agent list` every 15 s and exits with one JSON line,
`{"events": [{agent, event, from, to}], "agents": [{agent, status, tab_id, pane_id}]}`, on the
first of these:

| `event` | When | Desktop notification |
|---|---|---|
| `blocked` | an agent waits on a permission prompt or a question | yes, sound `request` |
| `finished` | an agent is now `done` (finished, not yet seen — also when that happened before the watcher started), or went from `working` to `idle` | yes, sound `done` |
| `gone` | an agent no longer exists (pane or tab closed, process ended) | yes, sound `done` |
| `summary` | an agent is working and nothing happened for 30 min (`--summary-minutes`) | no |
| `no_agents` | nothing to watch | no |
| `timeout` | 8 h passed (`--max-hours`) | no |

- The JSON also has `"watched": {"prefix", "config"}`. `no_agents` together with the wrong prefix
  or `(built-in defaults)` means the watcher ran outside the workspace: `cd` there and start it again.
- With no agent working, there is no summary.
- Each watcher keeps its last state (herdr workspace + role + tab) in
  `~/.local/state/herdr-agent-team/`, so a restart neither repeats nor misses a change.
- `--no-notify` turns notifications off; `--reset` forgets the state.
- Exit 2 with `{"error": …}`: not inside herdr, or `herdr agent list` failed 3 times in a row.

Read an agent by hand:

```bash
herdr agent list
herdr agent read <name> --source recent-unwrapped --lines 80   # latest output
herdr agent read <name> --source visible                       # what a blocked prompt shows
```

If a reply is too long for `agent read`, ask the agent to write it to a file under `report_dir`
and reply with the path.

## Close

```bash
team.py record <id>          # first: the last session ids
herdr pane close <pane_id>   # manager: a finished review pane, after the user agrees
herdr tab close <tab_id>     # dispatcher: a finished ticket tab, after the user agrees
```

Closing ends the agents in it; [reopen](#reopen-a-ticket) them from the roster. Never close the dispatcher's tab or the user's own tabs.
