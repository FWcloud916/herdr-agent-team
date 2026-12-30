#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Helper for the herdr agent team: config, launch arguments, prompts and the watcher.

Subcommands (all print JSON or plain text on stdout; errors go to stderr, exit 2):

  config                      the resolved team config as JSON
  names <ticket-id> [--slug]  agent names and tab label for a ticket as JSON
  launch-args <role> <id>     the Claude Code arguments for a role (what follows `--` in
                              `herdr agent start`), shell-quoted on one line (--json: a list);
                              role is manager, dev or review. Writes the merged settings file.
                              --resume <agent>: continue that agent's recorded conversation
  record <id>                 save the ticket's running agents to the roster (--finished: done)
  roster [id]                 recorded agents by ticket: open, reopenable, lost or finished
  prompt <name> [k=v ...]     render a prompt template (config prompts first, then built-in)
  watch [--role R] [--tab T]  wait until an agent of the team needs attention, print the event

Config lookup, first match wins:
  1. $AGENT_TEAM_CONFIG (a config.toml path)
  2. .agent-team/config.toml in the current directory or any parent
  3. built-in defaults (workspace = current directory)

The roster (one JSON file per agent under the state directory) keeps each agent's session id,
so a closed agent can be reopened with its conversation. `watch` updates it on every poll.

Read-only towards herdr except `herdr notification show` (watch, unless --no-notify).
It never starts, prompts or answers an agent.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # not on Windows: updates are still atomic, only unlocked
    fcntl = None  # type: ignore[assignment]

SKILL_DIR = Path(__file__).absolute().parent.parent
BUILTIN_PROMPTS = SKILL_DIR / "prompts"
BUILTIN_SETTINGS = SKILL_DIR / "settings"
ROLES = ("manager", "dev", "review")

BUILTIN_JOBS: dict[str, dict[str, str]] = {
    # first: which agent the manager opens first ("dev" or "review").
    # dev / review / fix / decision: prompt template names.
    "develop": {
        "first": "dev",
        "dev": "dev-develop",
        "review": "review-change",
        "fix": "dev-fix",
    },
    "review": {"first": "review", "review": "review-change"},
}

LANGUAGE_LINE = {
    "en": "",
    "zh-Hant": "請全程用繁體中文回覆。",
    "zh-Hans": "请全程用简体中文回复。",
    "ja": "常に日本語で返答してください。",
}


class TeamError(Exception):
    """A user-facing error (bad config, missing template variable, …)."""


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


@dataclass
class Config:
    config_path: str  # "" for built-in defaults
    config_dir: str  # real path of the config's directory ("" for defaults)
    workspace: str
    prefix: str = "t"
    language: str = "en"
    tab_label: str = "{KEY} {slug}"
    report_dir: str = ""
    ticket_info: str = ""  # shell command template to show a ticket, e.g. "gh issue view {id}"
    deploy_command: str = ""  # slash command template sent to dev after the user's yes
    jobs: dict[str, dict[str, str]] = field(default_factory=dict)
    settings: dict[str, str] = field(default_factory=dict)  # role -> extra settings file
    prompt_dirs: list[str] = field(default_factory=list)
    vars: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _state_home() -> Path:
    return (
        Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
        / "herdr-agent-team"
    )


def find_config(start: Path) -> Path | None:
    env = os.environ.get("AGENT_TEAM_CONFIG")
    if env:
        path = Path(env).expanduser()
        if not path.is_file():
            raise TeamError(f"AGENT_TEAM_CONFIG points to a missing file: {path}")
        return path
    for directory in (start, *start.parents):
        candidate = directory / ".agent-team" / "config.toml"
        if candidate.is_file():
            return candidate
    return None


def _expand(value: str, base: dict[str, str]) -> str:
    """Expand ~ and {config_dir} / {workspace} / {home} in a path-like config value."""
    for name, replacement in base.items():
        value = value.replace("{" + name + "}", replacement)
    return os.path.expanduser(value)


def _is_inside(child: str, parent: str) -> bool:
    try:
        Path(child).resolve().relative_to(Path(parent).resolve())
    except ValueError:
        return False
    return True


def _load_jobs(raw: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Built-in jobs overridden / extended by the config's [jobs.*] tables, validated."""
    jobs = {name: dict(job) for name, job in BUILTIN_JOBS.items()}
    for name, job in raw.items():
        jobs[name] = {k: str(v) for k, v in job.items()}
    for name, job in jobs.items():
        first = job.get("first")
        if first not in ("dev", "review"):
            raise TeamError(f"jobs.{name}.first must be 'dev' or 'review'")
        if not job.get(first):
            raise TeamError(f"jobs.{name} starts with {first} but names no {first} prompt")
    return jobs


def load_config(start: Path | None = None) -> Config:
    start = (start or Path.cwd()).absolute()
    path = find_config(start)
    if path is None:
        cfg = Config(config_path="", config_dir="", workspace=str(start))
        data: dict[str, Any] = {}
    else:
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise TeamError(f"cannot read {path}: {exc}") from exc
        # The workspace is where .agent-team/ sits (not resolved: it may be a symlink farm);
        # a config named by $AGENT_TEAM_CONFIG defaults to the current directory instead.
        found_by_walk = path.parent.name == ".agent-team" and not os.environ.get(
            "AGENT_TEAM_CONFIG"
        )
        cfg = Config(
            config_path=str(path),
            config_dir=str(path.parent.resolve()),
            workspace=str(path.parent.parent.absolute() if found_by_walk else start),
        )

    team = data.get("team", {})
    base = {"config_dir": cfg.config_dir, "home": str(Path.home())}
    if "workspace" in team:
        cfg.workspace = _expand(str(team["workspace"]), base)
    base["workspace"] = cfg.workspace
    for key in ("prefix", "language", "tab_label", "ticket_info", "deploy_command"):
        if key in team:
            setattr(cfg, key, str(team[key]))
    try:
        cfg.tab_label.format(KEY="", key="", id="", slug="")
    except (KeyError, IndexError, ValueError) as exc:
        raise TeamError(
            f"team.tab_label may use only {{KEY}} {{key}} {{id}} {{slug}}: {exc}"
        ) from exc
    if not re.fullmatch(r"[a-z][a-z0-9]*", cfg.prefix):
        raise TeamError(f"team.prefix must be lowercase letters / digits, got {cfg.prefix!r}")
    cfg.report_dir = _expand(str(team.get("report_dir", str(_state_home() / "reports"))), base)
    if _is_inside(cfg.report_dir, cfg.workspace):
        cfg.warnings.append(
            f"report_dir {cfg.report_dir} is inside the workspace; review agents cannot write there"
        )

    cfg.jobs = _load_jobs(data.get("jobs", {}))

    for role, extra in data.get("settings", {}).items():
        if role not in ROLES:
            raise TeamError(f"settings.{role}: role must be one of {', '.join(ROLES)}")
        cfg.settings[role] = _expand(str(extra), base)
    prompts = data.get("prompts", {}).get("dir")
    if prompts:
        cfg.prompt_dirs.append(_expand(str(prompts), base))
    cfg.prompt_dirs.append(str(BUILTIN_PROMPTS))
    cfg.vars = {k: _expand(str(v), base) for k, v in data.get("vars", {}).items()}
    return cfg


def names(cfg: Config, ticket_id: str, slug: str = "") -> dict[str, str]:
    """Agent names and the tab label for one ticket."""
    key = ticket_key(cfg, ticket_id)
    tab = cfg.tab_label.format(KEY=key.upper(), key=key, id=ticket_id, slug=slug).strip()
    return {
        "key": key,
        "manager": f"{key}-mgr",
        "dev": f"{key}-dev",
        "review": f"{key}-review",
        "tab": tab,
    }


def ticket_key(cfg: Config, ticket_id: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]", "", ticket_id.lower())
    if not cleaned:
        raise TeamError(f"ticket id {ticket_id!r} has no letters or digits")
    if cleaned.startswith(cfg.prefix) and cleaned != cfg.prefix:
        cleaned = cleaned[len(cfg.prefix) :]
    return f"{cfg.prefix}{cleaned}"


# ---------------------------------------------------------------------------
# Launch arguments
# ---------------------------------------------------------------------------


def merge_settings(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """Union of permissions.allow / ask / deny (order kept, no duplicates).

    Other top-level keys: the extra file wins.
    """
    merged = {**base, **{k: v for k, v in extra.items() if k != "permissions"}}
    perms: dict[str, list[str]] = {}
    for source in (base.get("permissions", {}), extra.get("permissions", {})):
        for kind, rules in source.items():
            bucket = perms.setdefault(kind, [])
            bucket.extend(rule for rule in rules if rule not in bucket)
    merged["permissions"] = perms
    return merged


def settings_file(cfg: Config, role: str) -> Path:
    base = json.loads((BUILTIN_SETTINGS / f"{role}.json").read_text(encoding="utf-8"))
    extra_path = cfg.settings.get(role)
    if extra_path:
        try:
            extra = json.loads(Path(extra_path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise TeamError(f"settings.{role}: cannot read {extra_path}: {exc}") from exc
        base = merge_settings(base, extra)
    text = json.dumps(base, indent=2, ensure_ascii=False) + "\n"
    digest = hashlib.sha256(text.encode()).hexdigest()[:12]
    out = _state_home() / "settings" / f"{role}-{digest}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    if not out.exists():
        out.write_text(text, encoding="utf-8")
    return out


def launch_args(cfg: Config, role: str, ticket_id: str) -> list[str]:
    if role not in ROLES:
        raise TeamError(f"role must be one of {', '.join(ROLES)}")
    key = ticket_key(cfg, ticket_id)
    args = [
        "--permission-mode",
        "auto",
        "--add-dir",
        cfg.workspace,
        "--name",
        f"{key} {role}",
        "--settings",
        str(settings_file(cfg, role)),
    ]
    if role in ("manager", "review"):
        # Absolute-path rule: '//' + path. They may write only outside the workspace.
        args += ["--disallowedTools", f"Edit(/{Path(cfg.workspace).absolute()}/**)"]
    return args


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

PLACEHOLDER = re.compile(r"\{\{\s*([a-z_][a-z0-9_]*)\s*\}\}")


def find_prompt(cfg: Config, name: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise TeamError(f"bad prompt name {name!r}")
    for directory in cfg.prompt_dirs:
        candidate = Path(directory) / f"{name}.md"
        if candidate.is_file():
            return candidate
    raise TeamError(f"no prompt template {name!r} in {', '.join(cfg.prompt_dirs)}")


def render(template: str, values: dict[str, str]) -> str:
    missing = sorted({m.group(1) for m in PLACEHOLDER.finditer(template)} - values.keys())
    if missing:
        raise TeamError(f"missing template values: {', '.join(missing)} (pass them as key=value)")
    return PLACEHOLDER.sub(lambda m: values[m.group(1)], template).strip() + "\n"


def prompt_values(cfg: Config, given: dict[str, str]) -> dict[str, str]:
    values = {
        "workspace": cfg.workspace,
        "report_dir": cfg.report_dir,
        "language_line": LANGUAGE_LINE.get(cfg.language, f"Always reply in {cfg.language}."),
        "skill": "/herdr-agent-team:agent-team",
        **cfg.vars,
        **given,
    }
    ticket_id = values.get("id")
    if ticket_id:
        n = names(cfg, ticket_id, values.get("slug", ""))
        values.setdefault("key", n["key"])
        values.setdefault("KEY", n["key"].upper())
        values.setdefault("tab", n["tab"])
        values.setdefault("ticket_report_dir", str(Path(cfg.report_dir) / n["key"]))
    return values


def render_prompt(cfg: Config, name: str, given: dict[str, str]) -> str:
    template = find_prompt(cfg, name).read_text(encoding="utf-8")
    # Drop a leading HTML comment block (template documentation).
    template = re.sub(r"\A\s*<!--.*?-->\s*", "", template, flags=re.S)
    return render(template, prompt_values(cfg, given))


# ---------------------------------------------------------------------------
# Watcher
# ---------------------------------------------------------------------------

DONE_STATES = frozenset({"idle", "done"})
SOUND = {"blocked": "request", "finished": "done", "gone": "done"}
NOTIFY_TEXT = {
    "en": {
        "blocked": "{name} needs you",
        "finished": "{name} finished a turn",
        "gone": "{name} ended",
        "body": "{before} → {after}; see the manager's report",
        "ended": "(ended)",
    },
    "zh-Hant": {
        "blocked": "{name} 在等你",
        "finished": "{name} 做完一輪",
        "gone": "{name} 已結束",
        "body": "{before} → {after}，回 manager 看回報",
        "ended": "（已結束）",
    },
}


def role_patterns(prefix: str) -> dict[str, re.Pattern[str]]:
    key = rf"{re.escape(prefix)}[a-z0-9]+"
    return {
        "all": re.compile(rf"^{key}-(mgr|dev|review(-[a-z0-9]+)?)$"),
        "manager": re.compile(rf"^{key}-mgr$"),
        "worker": re.compile(rf"^{key}-(dev|review(-[a-z0-9]+)?)$"),
    }


def team_agents(
    listing: dict[str, Any], pattern: re.Pattern[str], tab: str | None = None
) -> dict[str, dict[str, str]]:
    """{name: {status, tab_id, pane_id}} for the watched agents in `herdr agent list` JSON."""
    agents = (listing.get("result") or {}).get("agents") or []
    team: dict[str, dict[str, str]] = {}
    for agent in agents:
        name = agent.get("name") or ""
        if pattern.match(name) and (tab is None or agent.get("tab_id") == tab):
            team[name] = {
                "status": str(agent.get("agent_status") or "unknown"),
                "tab_id": str(agent.get("tab_id") or ""),
                "pane_id": str(agent.get("pane_id") or ""),
            }
    return team


def diff(prev: dict[str, dict[str, str]], cur: dict[str, dict[str, str]]) -> list[dict[str, str]]:
    """Events between two snapshots, in name order. A new agent alone is not an event.

    `done` (herdr: finished, not yet seen) counts as finished even without a `working`
    poll before it, so a turn that ends before the watcher starts is not missed.
    """
    events: list[dict[str, str]] = []
    for name in sorted(prev.keys() | cur.keys()):
        before = prev.get(name, {}).get("status")
        after = cur.get(name, {}).get("status")
        if after is None:
            events.append({"agent": name, "event": "gone", "from": before or "", "to": ""})
        elif after == "blocked" and before != "blocked":
            events.append({"agent": name, "event": "blocked", "from": before or "", "to": after})
        elif (after == "done" and before != "done") or (
            after in DONE_STATES and before == "working"
        ):
            events.append({"agent": name, "event": "finished", "from": before or "", "to": after})
    return events


def load_state(path: Path) -> dict[str, dict[str, str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_state(path: Path, state: dict[str, dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def herdr_list(herdr: str, what: str = "agent") -> dict[str, Any]:
    out = subprocess.run(
        [herdr, what, "list"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or f"herdr {what} list exited {out.returncode}")
    return json.loads(out.stdout)


def notify(herdr: str, language: str, event: dict[str, str]) -> None:
    """Best-effort desktop notification; a failure never stops the watcher."""
    kind = event["event"]
    if kind not in SOUND:
        return
    text = NOTIFY_TEXT.get(language, NOTIFY_TEXT["en"])
    title = text[kind].format(name=event["agent"])
    body = text["body"].format(before=event["from"] or "?", after=event["to"] or text["ended"])
    subprocess.run(
        [herdr, "notification", "show", title, "--body", body, "--sound", SOUND[kind]],
        capture_output=True,
        timeout=10,
        check=False,
    )


def watch(
    fetch: Callable[[], dict[str, Any]],
    state_path: Path,
    *,
    pattern: re.Pattern[str],
    interval: float,
    summary_seconds: float,
    max_seconds: float,
    max_errors: int,
    tab: str | None = None,
    on_event: Callable[[dict[str, str]], None] = lambda _e: None,
    on_listing: Callable[[dict[str, Any]], None] = lambda _l: None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[int, dict[str, Any]]:
    """Poll until there is something to report. Returns (exit code, JSON payload).

    Each poll is compared with the previous one; the first with the state the last run
    ended with, so a restart neither repeats an event nor misses a change in between.
    """
    prev = load_state(state_path)
    start = last_event = clock()
    errors = 0
    while True:
        try:
            listing = fetch()
            team = team_agents(listing, pattern, tab)
            errors = 0
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
            errors += 1
            if errors >= max_errors:
                return 2, {"error": f"herdr agent list failed {errors} times: {exc}"}
            sleep(interval)
            continue

        on_listing(listing)
        events = diff(prev, team)
        now = clock()
        if not team:
            events.append({"agent": "", "event": "no_agents", "from": "", "to": ""})
        elif not events:
            working = any(a["status"] == "working" for a in team.values())
            if working and now - last_event >= summary_seconds:
                events.append({"agent": "", "event": "summary", "from": "", "to": ""})
            elif now - start >= max_seconds:
                events.append({"agent": "", "event": "timeout", "from": "", "to": ""})
            if not working:
                last_event = now  # idle team: the summary clock starts with the next work

        if events:
            save_state(state_path, team)
            for event in events:
                on_event(event)
            return 0, {
                "events": events,
                "agents": [{"agent": n, **info} for n, info in sorted(team.items())],
            }
        prev = team
        sleep(interval)


def default_state_path(role: str, tab: str | None) -> Path:
    """One state file per watcher: herdr workspace + role (+ tab for a ticket manager)."""
    workspace = os.environ.get("HERDR_WORKSPACE_ID", "default")
    key = "-".join(part for part in (workspace, role, tab) if part).replace(":", "_")
    return _state_home() / f"watch-{key}.json"


# ---------------------------------------------------------------------------
# Roster: which conversation belonged to which agent
# ---------------------------------------------------------------------------

ROSTER_REFRESH_SECONDS = 300  # rewrite an unchanged entry only this often (last_seen)


def roster_dir(cfg: Config) -> Path:
    workspace = str(Path(cfg.workspace).absolute())
    digest = hashlib.sha256(workspace.encode()).hexdigest()[:8]
    return _state_home() / "roster" / f"{Path(workspace).name}-{digest}"


def split_name(prefix: str, name: str) -> tuple[str, str] | None:
    """(ticket key, role) of a team agent name, or None for any other agent."""
    if not role_patterns(prefix)["all"].match(name):
        return None
    key, _, suffix = name.partition("-")
    return key, {"mgr": "manager", "dev": "dev"}.get(suffix, "review")


@contextlib.contextmanager
def _roster_lock(directory: Path) -> Iterator[None]:
    """Serialize read-modify-write: several watchers and `record` update the same entries."""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".lock").open("w") as handle:
        if fcntl is not None:
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def _write_entry(directory: Path, entry: dict[str, Any]) -> None:
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(entry, handle, ensure_ascii=False, indent=2)
    Path(tmp).replace(directory / f"{entry['name']}.json")


def load_roster(cfg: Config) -> dict[str, dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}
    for path in sorted(roster_dir(cfg).glob("*.json")):
        entry = load_state(path)
        if entry.get("name") == path.stem:
            entries[path.stem] = entry
    return entries


def merge_entry(old: dict[str, Any], agent: dict[str, Any], now: float) -> dict[str, Any]:
    """The roster entry after seeing `agent` (a row of `herdr agent list`) alive."""
    session = str((agent.get("agent_session") or {}).get("value") or "")
    entry = {
        "session": "",
        "previous_sessions": [],
        "cwd": "",
        "tab_label": "",
        "job": "",
        **old,
        "name": agent["name"],
        "kind": str(agent.get("agent") or old.get("kind") or ""),
        "last_seen": int(now),
        "finished": False,
    }
    # No session reported (yet): keep what is known. The directory is taken together with the
    # session, because `claude --resume` looks the session up by the directory it started in.
    if session and session != entry["session"]:
        history = [s for s in entry["previous_sessions"] if s != session]
        if entry["session"]:
            history.append(entry["session"])
        entry["previous_sessions"] = history
        entry["session"] = session
        entry["cwd"] = str(agent.get("cwd") or "")
    return entry


def update_roster(
    cfg: Config,
    listing: dict[str, Any],
    *,
    key: str | None = None,
    labels: dict[str, str] | None = None,
    job: str = "",
    now: float | None = None,
) -> list[str]:
    """Save the running team agents (of one ticket, or all). Returns the names seen."""
    now = time.time() if now is None else now
    seen: list[str] = []
    directory = roster_dir(cfg)
    rows = [
        (agent, parts)
        for agent in (listing.get("result") or {}).get("agents") or []
        if (parts := split_name(cfg.prefix, agent.get("name") or "")) and key in (None, parts[0])
    ]
    if not rows:
        return seen
    with _roster_lock(directory):
        for agent, (ticket, role) in rows:
            old = load_state(directory / f"{agent['name']}.json")
            entry = merge_entry(old, agent, now)
            entry.update(key=ticket, role=role)
            label = (labels or {}).get(str(agent.get("tab_id") or ""))
            if label:
                entry["tab_label"] = label
            if job:
                entry["job"] = job
            seen.append(agent["name"])
            unchanged = {**entry, "last_seen": 0} == {**old, "last_seen": 0}
            if not unchanged or now - old.get("last_seen", 0) >= ROSTER_REFRESH_SECONDS:
                _write_entry(directory, entry)
    return sorted(seen)


def finish_ticket(cfg: Config, key: str) -> list[str]:
    """Mark every recorded agent of a ticket as finished. Returns their names."""
    directory = roster_dir(cfg)
    with _roster_lock(directory):
        entries = [e for e in load_roster(cfg).values() if e.get("key") == key]
        for entry in entries:
            _write_entry(directory, {**entry, "finished": True})
    return [e["name"] for e in entries]


def why_not_resumable(entry: dict[str, Any]) -> str:
    """Empty when the recorded conversation can be continued, else the reason."""
    session = str(entry.get("session") or "")
    if entry.get("kind") != "claude":
        return f"reopening is only supported for claude, not {entry.get('kind') or 'unknown'}"
    if not re.fullmatch(r"[A-Za-z0-9-]+", session):
        return "no session id was recorded"
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    if not any((home / "projects").glob(f"*/{session}.jsonl")):
        return "the conversation file no longer exists (Claude Code deletes old ones)"
    if not Path(entry.get("cwd") or "/nonexistent").is_dir():
        return f"its directory no longer exists: {entry.get('cwd') or '(not recorded)'}"
    return ""


def roster_view(cfg: Config, listing: dict[str, Any], key: str | None = None) -> dict[str, Any]:
    """Recorded agents grouped by ticket, most recently seen ticket first."""
    live = team_agents(listing, role_patterns(cfg.prefix)["all"])
    tickets: dict[str, dict[str, Any]] = {}
    for name, entry in load_roster(cfg).items():
        if key not in (None, entry["key"]):
            continue
        reason = ""
        if name in live:
            state = "open"
        elif entry.get("finished"):
            state = "finished"
        else:
            reason = why_not_resumable(entry)
            state = "lost" if reason else "reopenable"
        ticket = tickets.setdefault(
            entry["key"], {"key": entry["key"], "tab": "", "job": "", "last_seen": 0, "agents": []}
        )
        ticket["tab"] = ticket["tab"] or entry.get("tab_label", "")
        if entry["role"] == "manager" or not ticket["job"]:
            ticket["job"] = entry.get("job", "") or ticket["job"]
        ticket["last_seen"] = max(ticket["last_seen"], entry.get("last_seen", 0))
        row = {"agent": name, "role": entry["role"], "state": state}
        row |= {"session": entry.get("session", ""), "cwd": entry.get("cwd", "")}
        if reason:
            row["reason"] = reason
        ticket["agents"].append(row)
    ordered = sorted(tickets.values(), key=lambda t: -t["last_seen"])
    for ticket in ordered:
        ticket["tab"] = ticket["tab"] or ticket["key"].upper()
        ticket["last_seen"] = time.strftime("%Y-%m-%d %H:%M", time.localtime(ticket["last_seen"]))
    return {"roster": str(roster_dir(cfg)), "tickets": ordered}


def resume_args(cfg: Config, role: str, ticket_id: str, name: str) -> list[str]:
    """What to add to the launch arguments to continue a recorded agent's conversation."""
    if split_name(cfg.prefix, name) != (ticket_key(cfg, ticket_id), role):
        raise TeamError(f"{name!r} is not the {role} agent of ticket {ticket_id}")
    entry = load_roster(cfg).get(name)
    if entry is None:
        raise TeamError(f"{name} is not in the roster {roster_dir(cfg)}")
    reason = why_not_resumable(entry)
    if reason:
        raise TeamError(f"cannot reopen {name}: {reason}")
    return ["--resume", entry["session"]]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="team.py", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("config", help="print the resolved config as JSON")
    k = sub.add_parser("names", help="agent names and tab label for a ticket")
    k.add_argument("ticket_id")
    k.add_argument("--slug", default="", help="2-4 word ticket slug for the tab label")
    la = sub.add_parser("launch-args", help="Claude Code arguments for a role, shell-quoted")
    la.add_argument("role", choices=ROLES)
    la.add_argument("ticket_id")
    la.add_argument("--json", action="store_true", help="print a JSON list instead")
    la.add_argument("--resume", metavar="AGENT", help="continue this agent's conversation")
    rec = sub.add_parser("record", help="save a ticket's running agents to the roster")
    rec.add_argument("ticket_id")
    rec.add_argument("--job", default="", help="the ticket's job, needed to reopen its manager")
    rec.add_argument("--finished", action="store_true", help="the ticket is done; run after close")
    rec.add_argument("--herdr", default="herdr", help="herdr binary")
    ros = sub.add_parser("roster", help="recorded agents by ticket, as JSON")
    ros.add_argument("ticket_id", nargs="?")
    ros.add_argument("--herdr", default="herdr", help="herdr binary")
    pr = sub.add_parser("prompt", help="render a prompt template")
    pr.add_argument("name")
    pr.add_argument("values", nargs="*", metavar="key=value")
    w = sub.add_parser("watch", help="wait for the next team event")
    w.add_argument(
        "--role",
        choices=("all", "manager", "worker"),
        default="all",
        help="manager: ticket managers (dispatcher); worker: dev / review (manager)",
    )
    w.add_argument("--tab", default=None, help="only agents in this herdr tab id, e.g. w1:t5")
    w.add_argument("--interval", type=float, default=15, help="seconds between polls (15)")
    w.add_argument(
        "--summary-minutes",
        type=float,
        default=30,
        help="summary after this long without events while an agent works (30)",
    )
    w.add_argument("--max-hours", type=float, default=8, help="safety stop (8)")
    w.add_argument("--max-errors", type=int, default=3, help="herdr failures in a row (3)")
    w.add_argument("--state", type=Path, default=None, help="last reported state (JSON)")
    w.add_argument("--herdr", default="herdr", help="herdr binary")
    w.add_argument("--no-notify", action="store_true", help="no desktop notifications")
    w.add_argument("--reset", action="store_true", help="forget the last reported state first")
    return p


def _pairs(values: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in values:
        name, sep, value = item.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise TeamError(f"expected key=value, got {item!r}")
        out[name] = value
    return out


def _watch(cfg: Config, args: argparse.Namespace) -> int:
    if os.environ.get("HERDR_ENV") != "1":
        print(json.dumps({"error": "not inside herdr (HERDR_ENV != 1)"}))
        return 2
    state_path = args.state or default_state_path(args.role, args.tab)
    if args.reset:
        state_path.unlink(missing_ok=True)

    def remember(listing: dict[str, Any]) -> None:
        try:
            update_roster(cfg, listing)
        except OSError as exc:  # the watcher matters more than the roster
            print(f"WARN: roster not updated: {exc}", file=sys.stderr)

    code, payload = watch(
        lambda: herdr_list(args.herdr),
        state_path,
        pattern=role_patterns(cfg.prefix)[args.role],
        interval=args.interval,
        summary_seconds=args.summary_minutes * 60,
        max_seconds=args.max_hours * 3600,
        max_errors=args.max_errors,
        tab=args.tab,
        on_event=(lambda _e: None)
        if args.no_notify
        else (lambda e: notify(args.herdr, cfg.language, e)),
        on_listing=remember,
    )
    # Say which config and prefix were used: running from the wrong directory picks the
    # default prefix and silently sees no team.
    payload["watched"] = {"prefix": cfg.prefix, "config": cfg.config_path or "(built-in defaults)"}
    print(json.dumps(payload, ensure_ascii=False))
    return code


def _herdr_json(herdr: str, what: str = "agent") -> dict[str, Any]:
    try:
        return herdr_list(herdr, what)
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise TeamError(f"herdr {what} list failed: {exc}") from exc


def _record(cfg: Config, args: argparse.Namespace) -> dict[str, Any]:
    key = ticket_key(cfg, args.ticket_id)
    if args.job and args.job not in cfg.jobs:
        raise TeamError(f"unknown job {args.job!r}; known: {', '.join(cfg.jobs)}")
    listing = _herdr_json(args.herdr)
    if args.finished:
        # A running agent would be marked open again by the next watcher poll.
        running = [
            n
            for n in team_agents(listing, role_patterns(cfg.prefix)["all"])
            if n.startswith(f"{key}-")
        ]
        if running:
            raise TeamError(f"still running: {', '.join(running)}; close the tab first")
        names_done = finish_ticket(cfg, key)
        if not names_done:
            raise TeamError(f"no agent of {key} is in the roster")
        return {"finished": names_done}
    tabs = (_herdr_json(args.herdr, "tab").get("result") or {}).get("tabs") or []
    labels = {str(t.get("tab_id")): str(t.get("label") or "") for t in tabs}
    seen = update_roster(cfg, listing, key=key, labels=labels, job=args.job)
    if not seen:
        raise TeamError(f"no running agent of {key}")
    entries = load_roster(cfg)
    result: dict[str, Any] = {"recorded": seen}
    missing = [name for name in seen if not entries[name]["session"]]
    if missing:
        result["no_session"] = missing
    return result


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        cfg = load_config()
        for warning in cfg.warnings:
            print(f"WARN: {warning}", file=sys.stderr)
        if args.cmd == "config":
            print(json.dumps(asdict(cfg), ensure_ascii=False, indent=2))
        elif args.cmd == "names":
            print(json.dumps(names(cfg, args.ticket_id, args.slug), ensure_ascii=False))
        elif args.cmd == "launch-args":
            argv_out = launch_args(cfg, args.role, args.ticket_id)
            if args.resume:
                argv_out += resume_args(cfg, args.role, args.ticket_id, args.resume)
            print(json.dumps(argv_out) if args.json else shlex.join(argv_out))
        elif args.cmd == "record":
            print(json.dumps(_record(cfg, args), ensure_ascii=False))
        elif args.cmd == "roster":
            key = ticket_key(cfg, args.ticket_id) if args.ticket_id else None
            view = roster_view(cfg, _herdr_json(args.herdr), key)
            print(json.dumps(view, ensure_ascii=False, indent=2))
        elif args.cmd == "prompt":
            sys.stdout.write(render_prompt(cfg, args.name, _pairs(args.values)))
        else:
            return _watch(cfg, args)
    except TeamError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
