# Changelog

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
