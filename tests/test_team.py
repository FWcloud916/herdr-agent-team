"""Tests for skills/agent-team/scripts/team.py.

The watcher gets a fake `herdr agent list`, a fake clock and a no-op sleep, so every state
transition runs instantly and herdr is never called. Config tests use temporary directories
and point XDG_STATE_HOME at a temporary directory too.
"""

import importlib.util
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

SCRIPT = Path(__file__).absolute().parent.parent / "skills" / "agent-team" / "scripts" / "team.py"
_spec = importlib.util.spec_from_file_location("team", SCRIPT)
assert _spec is not None and _spec.loader is not None
team = importlib.util.module_from_spec(_spec)
sys.modules["team"] = team
_spec.loader.exec_module(team)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("AGENT_TEAM_CONFIG", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


def _project(tmp_path: Path, toml: str) -> Path:
    workspace = tmp_path / "ws"
    (workspace / ".agent-team").mkdir(parents=True)
    (workspace / ".agent-team" / "config.toml").write_text(toml, encoding="utf-8")
    return workspace


# ---------------------------------------------------------------------------
# Config, names, launch arguments, prompts
# ---------------------------------------------------------------------------


def test_defaults_without_config(tmp_path: Path) -> None:
    cfg = team.load_config(tmp_path)
    assert cfg.config_path == ""
    assert cfg.workspace == str(tmp_path)
    assert cfg.prefix == "t"
    assert set(cfg.jobs) == {"develop", "review"}


def test_config_found_in_a_parent_directory(tmp_path: Path) -> None:
    workspace = _project(tmp_path, '[team]\nprefix = "rm"\nlanguage = "zh-Hant"\n')
    (workspace / "svc" / "src").mkdir(parents=True)
    cfg = team.load_config(workspace / "svc" / "src")
    assert cfg.workspace == str(workspace)
    assert (cfg.prefix, cfg.language) == ("rm", "zh-Hant")


def test_env_config_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _project(tmp_path, '[team]\nprefix = "rm"\n')
    other = tmp_path / "other.toml"
    other.write_text('[team]\nprefix = "gh"\n', encoding="utf-8")
    monkeypatch.setenv("AGENT_TEAM_CONFIG", str(other))
    cfg = team.load_config(tmp_path / "ws")
    assert (cfg.prefix, cfg.workspace) == ("gh", str(tmp_path / "ws"))


def test_report_dir_inside_workspace_warns(tmp_path: Path) -> None:
    workspace = _project(tmp_path, '[team]\nreport_dir = "{workspace}/reports"\n')
    cfg = team.load_config(workspace)
    assert any("inside the workspace" in w for w in cfg.warnings)


def test_bad_job_is_rejected(tmp_path: Path) -> None:
    workspace = _project(tmp_path, '[jobs.x]\nfirst = "review"\ndev = "a"\n')
    with pytest.raises(team.TeamError, match="names no review prompt"):
        team.load_config(workspace)


def test_names_strip_the_id_and_the_repeated_prefix(tmp_path: Path) -> None:
    cfg = team.load_config(_project(tmp_path, '[team]\nprefix = "rm"\n'))
    assert team.names(cfg, "RM37364", "cht-504") == {
        "key": "rm37364",
        "manager": "rm37364-mgr",
        "dev": "rm37364-dev",
        "review": "rm37364-review",
        "tab": "RM37364 cht-504",
    }
    assert team.ticket_key(cfg, "PROJ-12") == "rmproj12"


def test_launch_args_merge_extra_settings(tmp_path: Path) -> None:
    workspace = _project(
        tmp_path,
        '[settings]\ndev = "{config_dir}/dev.json"\n',
    )
    (workspace / ".agent-team" / "dev.json").write_text(
        json.dumps({"permissions": {"ask": ["Bash(tracker comment *)", "Bash(git push *)"]}}),
        encoding="utf-8",
    )
    cfg = team.load_config(workspace)
    args = team.launch_args(cfg, "dev", "7")
    assert args[:2] == ["--permission-mode", "auto"]
    assert "--disallowedTools" not in args
    settings = json.loads(Path(args[args.index("--settings") + 1]).read_text())
    ask = settings["permissions"]["ask"]
    assert "Bash(tracker comment *)" in ask
    assert ask.count("Bash(git push *)") == 1
    assert "Bash(git reset --hard *)" in settings["permissions"]["deny"]


def test_review_and_manager_cannot_write_the_workspace(tmp_path: Path) -> None:
    cfg = team.load_config(tmp_path)
    for role in ("review", "manager"):
        args = team.launch_args(cfg, role, "1")
        assert args[args.index("--disallowedTools") + 1] == f"Edit(/{tmp_path}/**)"


def test_prompt_renders_and_requires_values(tmp_path: Path) -> None:
    cfg = team.load_config(tmp_path)
    text = team.render_prompt(
        cfg, "manager", {"id": "9", "slug": "a-b", "job": "develop", "details": "d"}
    )
    assert "manage 9 develop" in text
    assert 'tab "T9 a-b"' in text
    assert "<!--" not in text
    with pytest.raises(team.TeamError, match="missing template values: details"):
        team.render_prompt(cfg, "manager", {"id": "9", "job": "develop"})


def test_project_prompt_overrides_builtin(tmp_path: Path) -> None:
    workspace = _project(tmp_path, '[prompts]\ndir = "{config_dir}/prompts"\n[vars]\nnotes = "N"\n')
    prompts = workspace / ".agent-team" / "prompts"
    prompts.mkdir()
    (prompts / "dev-develop.md").write_text("custom {{id}} {{notes}} {{key}}", encoding="utf-8")
    cfg = team.load_config(workspace)
    assert team.render_prompt(cfg, "dev-develop", {"id": "5"}) == "custom 5 N t5\n"


def test_every_builtin_job_points_to_existing_prompts(tmp_path: Path) -> None:
    cfg = team.load_config(tmp_path)
    for job in cfg.jobs.values():
        for key in ("dev", "review", "fix", "decision"):
            if job.get(key):
                team.find_prompt(cfg, job[key])


def test_builtin_prompts_ask_with_the_problem_first() -> None:
    for path in sorted(team.BUILTIN_PROMPTS.glob("*.md")):
        text = " ".join(path.read_text(encoding="utf-8").split())
        order = [text.find(word) for word in ("the problem", "the decision", "option")]
        assert -1 not in order and order == sorted(order), path.name
    assert "Decisions needed" in (team.BUILTIN_PROMPTS / "review-change.md").read_text()


def _anchors(path: Path) -> set[str]:
    heads = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.M)
    return {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in heads}


def test_links_in_the_docs_resolve() -> None:
    root = SCRIPT.parents[3]
    docs = [root / "README.md", *(root / "skills").rglob("*.md")]
    for doc in docs:
        for target in re.findall(r"\]\(([^)\s]+)\)", doc.read_text(encoding="utf-8")):
            if "://" in target:
                continue
            name, _, anchor = target.partition("#")
            file = doc.parent / name if name else doc
            assert file.exists(), f"{doc.name}: {target}"
            assert not anchor or anchor in _anchors(file), f"{doc.name}: {target}"


def test_versions_match() -> None:
    root = SCRIPT.parents[3]
    plugin = json.loads((root / ".claude-plugin" / "plugin.json").read_text())["version"]
    assert f'version = "{plugin}"' in (root / "pyproject.toml").read_text()
    assert f"## [{plugin}]" in (root / "CHANGELOG.md").read_text()


def test_settings_files_are_valid_json() -> None:
    for role in team.ROLES:
        data = json.loads((team.BUILTIN_SETTINGS / f"{role}.json").read_text())
        assert set(data["permissions"]) <= {"allow", "ask", "deny"}


# ---------------------------------------------------------------------------
# Watcher
# ---------------------------------------------------------------------------

PATTERNS = team.role_patterns("rm")


def _listing(**agents: str) -> dict:
    rows = [
        {"name": name, "agent_status": status, "tab_id": f"w1:{name}", "pane_id": f"p-{name}"}
        for name, status in agents.items()
    ]
    rows.append({"agent_status": "working", "tab_id": "w1:t1", "pane_id": "w1:p1"})  # dispatcher
    return {"result": {"agents": rows}}


class _Fake:
    """Feeds listings in order (the last one repeats) and advances a fake clock."""

    def __init__(self, *listings: dict, step: float = 15):
        self.listings = list(listings)
        self.calls = 0
        self.now = 0.0
        self.step = step

    def fetch(self) -> dict:
        listing = self.listings[min(self.calls, len(self.listings) - 1)]
        self.calls += 1
        return listing

    def sleep(self, _seconds: float) -> None:
        self.now += self.step

    def clock(self) -> float:
        return self.now


def _watch(fake: _Fake, state: Path, role: str = "all", **kw):
    opts = {"interval": 15, "summary_seconds": 1800, "max_seconds": 8 * 3600, "max_errors": 3}
    opts.update(kw)
    return team.watch(
        fake.fetch, state, pattern=PATTERNS[role], sleep=fake.sleep, clock=fake.clock, **opts
    )


def _kinds(payload: dict) -> list[tuple[str, str]]:
    return [(e["agent"], e["event"]) for e in payload["events"]]


def test_only_team_names_are_watched() -> None:
    listing = _listing(**{"rm1-dev": "working", "rm1-review-2": "idle", "rm1-mgr": "done"})
    listing["result"]["agents"] += [
        {"name": "smoke-review", "agent_status": "blocked"},
        {"name": "t1-dev", "agent_status": "blocked"},
    ]
    assert sorted(team.team_agents(listing, PATTERNS["all"])) == [
        "rm1-dev",
        "rm1-mgr",
        "rm1-review-2",
    ]


def test_role_and_tab_filters() -> None:
    listing = _listing(**{"rm1-mgr": "working", "rm1-dev": "working", "rm2-mgr": "idle"})
    listing["result"]["agents"].append(
        {"name": "rm2-review", "agent_status": "working", "tab_id": "w1:t9", "pane_id": "p"}
    )
    assert sorted(team.team_agents(listing, PATTERNS["manager"])) == ["rm1-mgr", "rm2-mgr"]
    assert sorted(team.team_agents(listing, PATTERNS["worker"])) == ["rm1-dev", "rm2-review"]
    assert sorted(team.team_agents(listing, PATTERNS["worker"], "w1:t9")) == ["rm2-review"]


def test_state_path_differs_per_role_and_tab(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HERDR_WORKSPACE_ID", "w1")
    paths = {
        team.default_state_path("manager", None),
        team.default_state_path("worker", "w1:t5"),
        team.default_state_path("worker", "w1:t6"),
    }
    assert len(paths) == 3


def test_working_to_done_is_finished(tmp_path: Path) -> None:
    fake = _Fake(_listing(**{"rm1-dev": "working"}), _listing(**{"rm1-dev": "done"}))
    code, payload = _watch(fake, tmp_path / "s.json")
    assert code == 0
    assert _kinds(payload) == [("rm1-dev", "finished")]
    assert json.loads((tmp_path / "s.json").read_text())["rm1-dev"]["status"] == "done"


def test_done_before_the_watcher_started_still_counts(tmp_path: Path) -> None:
    listing = _listing(**{"rm1-dev": "done", "rm1-review": "idle"})
    _, payload = _watch(_Fake(listing), tmp_path / "s.json")
    assert _kinds(payload) == [("rm1-dev", "finished")]
    fake = _Fake(listing, _listing(**{"rm1-dev": "idle", "rm1-review": "idle"}), step=600)
    _, payload = _watch(fake, tmp_path / "s.json", max_seconds=1200)
    assert _kinds(payload) == [("", "timeout")]


def test_blocked_is_reported_once_across_restarts(tmp_path: Path) -> None:
    state = tmp_path / "s.json"
    _, payload = _watch(_Fake(_listing(**{"rm1-dev": "blocked"})), state)
    assert _kinds(payload) == [("rm1-dev", "blocked")]
    fake = _Fake(
        _listing(**{"rm1-dev": "blocked"}),
        _listing(**{"rm1-dev": "working"}),
        _listing(**{"rm1-dev": "idle"}),
    )
    _, payload = _watch(fake, state)
    assert _kinds(payload) == [("rm1-dev", "finished")]


def test_dispatcher_ignores_worker_events(tmp_path: Path) -> None:
    fake = _Fake(
        _listing(**{"rm1-mgr": "working", "rm1-dev": "working"}),
        _listing(**{"rm1-mgr": "working", "rm1-dev": "blocked"}),
        _listing(**{"rm1-mgr": "idle", "rm1-dev": "blocked"}),
    )
    _, payload = _watch(fake, tmp_path / "s.json", role="manager")
    assert _kinds(payload) == [("rm1-mgr", "finished")]


def test_gone_agent(tmp_path: Path) -> None:
    fake = _Fake(
        _listing(**{"rm1-dev": "working", "rm1-review": "working"}),
        _listing(**{"rm1-dev": "working"}),
    )
    _, payload = _watch(fake, tmp_path / "s.json")
    assert _kinds(payload) == [("rm1-review", "gone")]


def test_summary_only_while_an_agent_works(tmp_path: Path) -> None:
    fake = _Fake(_listing(**{"rm1-dev": "working"}), step=600)
    _, payload = _watch(fake, tmp_path / "s.json")
    assert _kinds(payload) == [("", "summary")]


def test_idle_team_gets_no_summary_but_times_out(tmp_path: Path) -> None:
    fake = _Fake(_listing(**{"rm1-dev": "idle"}), step=600)
    _, payload = _watch(fake, tmp_path / "s.json", max_seconds=7200)
    assert _kinds(payload) == [("", "timeout")]


def test_no_team_agents_stops(tmp_path: Path) -> None:
    _, payload = _watch(_Fake(_listing()), tmp_path / "s.json")
    assert _kinds(payload) == [("", "no_agents")]


def test_herdr_errors_give_up(tmp_path: Path) -> None:
    def broken() -> dict:
        raise RuntimeError("socket gone")

    code, payload = team.watch(
        broken,
        tmp_path / "s.json",
        pattern=PATTERNS["all"],
        interval=1,
        summary_seconds=60,
        max_seconds=600,
        max_errors=3,
        sleep=lambda _s: None,
    )
    assert code == 2 and "socket gone" in payload["error"]


def test_events_reach_the_notifier(tmp_path: Path) -> None:
    seen: list[dict] = []
    fake = _Fake(_listing(**{"rm1-dev": "working"}), _listing(**{"rm1-dev": "blocked"}))
    _watch(fake, tmp_path / "s.json", on_event=seen.append)
    assert [e["event"] for e in seen] == ["blocked"]


def test_watch_refuses_outside_herdr(monkeypatch: pytest.MonkeyPatch, capsys, tmp_path) -> None:
    monkeypatch.delenv("HERDR_ENV", raising=False)
    monkeypatch.chdir(tmp_path)
    assert team.main(["watch"]) == 2
    assert "not inside herdr" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Roster
# ---------------------------------------------------------------------------


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    workspace = _project(tmp_path, '[team]\nprefix = "rm"\n')
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.chdir(workspace)
    return workspace


def _agent(name: str, session: str | None, cwd: Path, **extra) -> dict:
    row = {"name": name, "agent": "claude", "agent_status": "idle", "tab_id": "w1:t2"}
    row |= {"cwd": str(cwd), "pane_id": "p", **extra}
    if session:
        row["agent_session"] = {"value": session}
    return row


def _agents(*rows: dict) -> dict:
    return {"result": {"agents": list(rows)}}


def _transcript(tmp_path: Path, session: str) -> Path:
    path = tmp_path / "claude" / "projects" / "-ws" / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}\n")
    return path


def _states(cfg, listing: dict) -> dict[str, str]:
    view = team.roster_view(cfg, listing)
    return {a["agent"]: a["state"] for t in view["tickets"] for a in t["agents"]}


def test_split_name() -> None:
    assert team.split_name("rm", "rm1-mgr") == ("rm1", "manager")
    assert team.split_name("rm", "rm1-review-2") == ("rm1", "review")
    assert team.split_name("rm", "other") is None


def test_roster_follows_a_new_session_and_keeps_the_old_one(ws: Path) -> None:
    cfg = team.load_config()
    team.update_roster(cfg, _agents(_agent("rm1-dev", "a", ws)), job="develop", now=1)
    # The agent changed directory: the one its session started in stays.
    team.update_roster(cfg, _agents(_agent("rm1-dev", "a", ws / "sub")), now=2)
    assert team.load_roster(cfg)["rm1-dev"]["cwd"] == str(ws)
    team.update_roster(cfg, _agents(_agent("rm1-dev", None, ws)), now=3)
    team.update_roster(cfg, _agents(_agent("rm1-dev", "b", ws)), now=4)
    entry = team.load_roster(cfg)["rm1-dev"]
    assert (entry["session"], entry["previous_sessions"], entry["job"]) == ("b", ["a"], "develop")


def test_unchanged_entry_is_not_rewritten_every_poll(ws: Path) -> None:
    cfg = team.load_config()
    listing = _agents(_agent("rm1-dev", "a", ws))
    for now in (1000, 1015):
        team.update_roster(cfg, listing, now=now)
    assert team.load_roster(cfg)["rm1-dev"]["last_seen"] == 1000
    team.update_roster(cfg, listing, now=1000 + team.ROSTER_REFRESH_SECONDS)
    assert team.load_roster(cfg)["rm1-dev"]["last_seen"] == 1000 + team.ROSTER_REFRESH_SECONDS


def test_roster_states(ws: Path, tmp_path: Path) -> None:
    cfg = team.load_config()
    listing = _agents(
        _agent("rm1-mgr", "a", ws),
        _agent("rm1-dev", "gone", ws),
        _agent("rm2-dev", "c", ws, agent="codex"),
        _agent("other", "d", ws),
    )
    _transcript(tmp_path, "a")
    team.update_roster(cfg, listing)
    assert set(_states(cfg, listing).values()) == {"open"}
    assert _states(cfg, _agents()) == {
        "rm1-mgr": "reopenable",
        "rm1-dev": "lost",
        "rm2-dev": "lost",
    }
    team.finish_ticket(cfg, "rm1")
    assert _states(cfg, _agents())["rm1-mgr"] == "finished"
    team.update_roster(cfg, listing)  # opened again
    assert _states(cfg, _agents())["rm1-mgr"] == "reopenable"


def test_launch_args_resume(ws: Path, tmp_path: Path, capsys) -> None:
    cfg = team.load_config()
    team.update_roster(cfg, _agents(_agent("rm1-review-2", "abc", ws)))
    command = ["launch-args", "review", "1", "--resume", "rm1-review-2", "--json"]
    assert team.main(command) == 2
    assert "no longer exists" in capsys.readouterr().err
    _transcript(tmp_path, "abc")
    assert team.main(command) == 0
    args = json.loads(capsys.readouterr().out)
    assert args[-2:] == ["--resume", "abc"]
    assert "--settings" in args and "--disallowedTools" in args
    assert team.main(["launch-args", "dev", "1", "--resume", "rm1-review-2"]) == 2
    assert team.main(["launch-args", "dev", "1", "--resume", "rm1-dev"]) == 2


def test_watch_reports_every_listing(tmp_path: Path) -> None:
    seen: list[dict] = []
    working, done = _listing(**{"rm1-dev": "working"}), _listing(**{"rm1-dev": "done"})
    _watch(_Fake(working, done), tmp_path / "s.json", role="manager", on_listing=seen.append)
    assert seen == [working]  # also agents outside the watched role
    seen.clear()
    _watch(_Fake(working, done), tmp_path / "t.json", on_listing=seen.append)
    assert seen == [working, done]


def test_record_and_finish(ws: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    agents = _agents(_agent("rm1-mgr", "a", ws), _agent("rm2-mgr", "b", ws))
    tabs = {"result": {"tabs": [{"tab_id": "w1:t2", "label": "RM1 x"}]}}
    monkeypatch.setattr(
        team, "herdr_list", lambda _h, what="agent": tabs if what == "tab" else agents
    )
    assert team.main(["record", "1", "--job", "nope"]) == 2
    assert team.main(["record", "1", "--job", "develop"]) == 0
    entries = team.load_roster(team.load_config())
    assert list(entries) == ["rm1-mgr"]
    assert (entries["rm1-mgr"]["tab_label"], entries["rm1-mgr"]["job"]) == ("RM1 x", "develop")
    assert team.main(["record", "1", "--finished"]) == 2  # still running
    agents["result"]["agents"].clear()
    assert team.main(["record", "1"]) == 2
    assert team.main(["record", "1", "--finished"]) == 0
    capsys.readouterr()
    assert team.main(["roster", "1"]) == 0
    assert json.loads(capsys.readouterr().out)["tickets"][0]["agents"][0]["state"] == "finished"


def test_parallel_updates_lose_nothing(ws: Path) -> None:
    cfg = team.load_config()

    def write(i: int) -> None:
        # Every writer also reports a new session for the shared agent.
        rows = [_agent("rm1-dev", f"s{i}", ws), _agent(f"rm{i + 10}-dev", "x", ws)]
        team.update_roster(cfg, _agents(*rows), now=i)

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(write, range(40)))
    entries = team.load_roster(cfg)
    shared = entries["rm1-dev"]
    assert len(entries) == 41
    assert {shared["session"], *shared["previous_sessions"]} == {f"s{i}" for i in range(40)}
    assert not list(team.roster_dir(cfg).glob("*.tmp"))
