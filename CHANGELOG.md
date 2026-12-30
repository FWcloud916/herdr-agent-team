# Changelog

## [0.3.0] - 2026-12-30

### Added

- Roster: `watch` and the new `team.py record <id>` save each agent's session id, directory, tab
  label and job, so a closed agent can be found again. `team.py roster [id]` lists them as `open`,
  `reopenable`, `lost` (with the reason) or `finished`.
- `team.py launch-args <role> <id> --resume <agent>` continues a recorded conversation with the
  role's current permission settings.
- Dispatcher steps to pause the team and to reopen tickets; "Reopened" steps for the manager and the
  `manager-resume` prompt. Reopened dev / review agents wait for the user's go-ahead.

## [0.2.0] - 2026-12-30

### Changed

- Every question to the user states the problem, the decision and what each option leads to, one
  question per ticket (`references/questions.md`, Rule 8). Relayed questions are completed first.
- Review findings: one question per high-risk finding; low-risk findings are listed together in one
  question and explained when the user asks. The built-in review report starts with
  "Decisions needed".
- Project prompt templates replace the built-in ones: add the format to them (`references/config.md`).

## [0.1.0] - 2026-12-25

### Added

- Three-level herdr agent team: dispatcher, one tab and manager per ticket, dev and review agents
  as panes in the ticket's tab.
- Auto mode for every role with built-in ask / deny settings (`settings/{manager,dev,review}.json`).
- `team.py`: `config`, `names`, `launch-args` (merges project settings), `prompt` (templates with
  `{{value}}`), `watch` (role / tab filters, desktop notifications, state kept across restarts).
- Project config `.agent-team/config.toml`: ticket prefix, language, tab label, report directory,
  ticket info command, deploy command, prompt directory, extra settings, template values, jobs.
- Built-in jobs `develop` and `review`, with generic English prompts.
- `watch` output names the prefix and config it used (`watched`), so a watcher started outside
  the workspace is easy to spot.
