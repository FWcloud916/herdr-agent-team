# Project config: `.agent-team/config.toml`

Without a config the team works with built-in defaults: ticket prefix `t`, English replies, the
`develop` and `review` jobs, and generic prompts. A project adds its own workflow with a config.

## Where it is found

First match wins:

1. `$AGENT_TEAM_CONFIG` — path to a `config.toml`.
2. `.agent-team/config.toml` in the current directory or any parent.
3. Built-in defaults; the workspace is the current directory.

The workspace (the agents' working directory) is the directory that holds `.agent-team/` — or the
current directory when the config comes from `$AGENT_TEAM_CONFIG` — unless `team.workspace` says
otherwise. `.agent-team/` may be a symlink: relative paths in the config
use `{config_dir}`, the real path of the directory the config file is in.

## Example

```toml
[team]
prefix = "rm"                      # agent names rm123-mgr / -dev / -review
language = "zh-Hant"               # en (default), zh-Hant, zh-Hans, ja, or any language name
tab_label = "{KEY} {slug}"         # {KEY} {key} {id} {slug}
report_dir = "{config_dir}/../reports"   # must be outside the workspace
ticket_info = "my-tracker show {id}"     # optional: how the manager reads a ticket
deploy_command = "/deploy-staging {args}" # optional: sent to dev after the user's yes

[prompts]
dir = "{config_dir}/prompts"       # searched before the built-in prompts

[settings]                         # extra permission rules, merged into the built-in file
dev = "{config_dir}/settings/dev.json"
review = "{config_dir}/settings/review.json"
manager = "{config_dir}/settings/manager.json"

[vars]                             # extra values for prompt templates
notes_dir = "{config_dir}/../notes"

[jobs.develop]                     # override a built-in job
first = "dev"
dev = "my-develop"
review = "my-review"
fix = "my-fix"

[jobs.triage]                      # a new job: review first, then the user decides
first = "review"
review = "triage-review"
decision = "triage-decision"
```

Path values expand `~`, `{config_dir}`, `{workspace}` and `{home}`. `team.py config` prints the
resolved config and warns when `report_dir` is inside the workspace.

## Jobs

| Key | Meaning |
|---|---|
| `first` | `dev` or `review`: which agent the manager opens first |
| `dev` | prompt for the dev agent's first turn |
| `review` | prompt for the review agent |
| `fix` | prompt that sends the findings the user picked back to dev |
| `decision` | prompt that sends the user's decision about the change to dev |

Built-in jobs: `develop` (`dev-develop` → `review-change` → `dev-fix`) and `review`
(`review-change` only).

## Prompt templates

A template is `<name>.md` in a prompt directory. `{{value}}` is replaced; a missing value is an
error. An optional leading `<!-- … -->` comment documents the values the template needs and is
not sent.

Values that are always available:

| Value | Content |
|---|---|
| `workspace`, `report_dir` | from the config |
| `language_line` | one sentence telling the agent which language to reply in (empty for English) |
| `skill` | the slash command of this skill, `/herdr-agent-team:agent-team` |
| `key`, `KEY`, `tab`, `ticket_report_dir` | derived from `id` (and `slug`) when `id` is given |
| every key of `[vars]` | from the config |

Everything else comes from the command line: `team.py prompt <name> id=123 details="…"`.

The protocol lines the manager reads must stay in every dev prompt: `STATUS:`, `READY FOR
REVIEW:` and `READY TO DEPLOY:`. A review prompt must end by replying with the report path.

Keep the question format too ([`questions.md`](questions.md)): a dev prompt tells the agent to state
the problem, the decision and the options when it needs the user; a review prompt puts a
"Decisions needed" part at the top of the report. Your templates replace the built-in ones, so they
do not get these lines by themselves.

## Extra settings

Claude Code settings JSON. Only `permissions.allow`, `ask` and `deny` are merged (concatenated,
without duplicates). Other keys replace the built-in ones. Use them for the project's own write
commands, for example a tracker CLI:

```json
{ "permissions": { "ask": ["Bash(my-tracker comment *)"] } }
```
