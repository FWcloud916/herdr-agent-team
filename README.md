# herdr-agent-team

A [Claude Code](https://code.claude.com) plugin that runs a three-level team of coding agents in
[herdr](https://herdr.dev), the terminal multiplexer for coding agents.

```
dispatcher (your session, its own tab)
 └─ tab "<KEY> <slug>"          one per ticket
     ├─ <key>-mgr     left       ticket manager: dispatches, tracks, relays, asks before deploys
     ├─ <key>-dev     right top  plans and implements, opens the merge / pull request
     └─ <key>-review  right below reviews the change, writes a local report
```

- **You approve which tickets to open.** The dispatcher then opens one tab per ticket and starts
  its manager. The manager opens the dev and review agents as panes and sends their prompts.
- **Auto mode with checkpoints.** Every agent runs in Claude Code's auto mode. `ask` rules stop
  pushes and code-host / tracker writes for your approval; `deny` rules block force pushes and
  hard resets. Managers and reviewers cannot write files in the workspace.
- **Nobody answers for you.** A blocked agent is reported to you; no agent answers another
  agent's permission prompt.
- **Questions you can answer cold.** Every request for a decision states the problem, the decision and
  what each option leads to, so you do not have to look up which ticket it was.
- **Proactive progress.** Background watchers wake the dispatcher (for managers) and each manager
  (for its dev and review agents) when an agent blocks, finishes a turn or ends, with a herdr
  desktop notification. While work runs, you get a summary every 30 minutes.
- **Close and come back.** The session id of every agent is recorded. Say "close the team for
  today" and later "reopen ticket 123": the manager, dev and review agents return with their
  conversations.
- **Your workflow.** A project config sets the ticket prefix, the reply language, prompt
  templates, extra permission rules and a deploy command.

## Requirements

- herdr 0.9 or later. Start Claude Code inside a herdr pane (`HERDR_ENV=1`).
- Claude Code with auto mode available.
- [uv](https://docs.astral.sh/uv/) and Python 3.11+ (the helper script uses only the standard library).

## Install

```bash
claude plugin marketplace add FWcloud916/herdr-agent-team
claude plugin install herdr-agent-team@herdr-agent-team
```

From a local clone: `claude plugin marketplace add /path/to/herdr-agent-team`.

## Use

In a herdr pane, start Claude Code in your workspace and run:

```
/herdr-agent-team:agent-team 123 456
```

The dispatcher proposes a tab per ticket and waits for your yes. Ask "how are the agents doing"
at any time; the watchers also report on their own.

## Configure a project

Optional. Put `.agent-team/config.toml` in the workspace (or set `AGENT_TEAM_CONFIG`):

```toml
[team]
prefix = "gh"                 # agents gh123-mgr / -dev / -review
language = "en"
ticket_info = "gh issue view {id}"

[prompts]
dir = "{config_dir}/prompts"  # your own templates override the built-in ones

[settings]
dev = "{config_dir}/settings/dev.json"   # extra ask / deny rules, merged into the built-in file
```

Full reference: [`skills/agent-team/references/config.md`](skills/agent-team/references/config.md).

## Layout

| Path | Content |
|---|---|
| `skills/agent-team/SKILL.md` | dispatcher steps and the rules for every level |
| `skills/agent-team/references/manager.md` | ticket manager steps |
| `skills/agent-team/references/questions.md` | how every level asks the user for a decision |
| `skills/agent-team/references/commands.md` | names, layout, permissions, herdr commands, watcher |
| `skills/agent-team/references/config.md` | project config and prompt templates |
| `skills/agent-team/prompts/` | built-in prompt templates |
| `skills/agent-team/settings/` | built-in permission rules per role |
| `skills/agent-team/scripts/team.py` | helper: `config`, `names`, `launch-args`, `prompt`, `watch`, `record`, `roster` |

## Develop

```bash
uv run --group dev python -m pytest -q
uv run --group dev ruff check . && uv run --group dev ruff format --check .
```

## License

MIT
