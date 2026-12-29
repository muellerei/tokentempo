"""The agent budget guard (PreToolUse hook for Agent)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional
from unittest import mock

from helpers import TempHomeTestCase

from tokentempo import guard, locking, paths
from tokentempo.config import Config
from tokentempo.jsonio import write_json_atomic

CLI = Path(__file__).resolve().parent.parent / "src" / "cli.py"


def window(level: str, forecast: float = 80.0, factor: Optional[float] = 1.2, hint: bool = False,
           used: float = 50.0) -> dict:
    return {"level": level, "factor": factor, "forecast_pct": forecast, "used_pct": used, "hint": hint,
            "reset_at": 0, "elapsed_pct": 50.0, "confidence": 0.8, "accuracy": None}


class GuardTestCase(TempHomeTestCase):
    def setUp(self) -> None:
        super().setUp()
        # Tests may themselves run inside `claude -p`; an interactive session is the default here.
        attended = mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ATTENDED": "1"})
        attended.start()
        self.addCleanup(attended.stop)
        self.now = time.time()
        self.root = Path(self._tmp.name) / "work"
        self.cwd = self.root / "repo"
        (self.cwd / ".claude" / "agents").mkdir(parents=True)
        self.user_agents = self.root / "home-agents"
        self.user_agents.mkdir()
        self.transcript = self.root / "projects" / "proj" / "sess-1.jsonl"
        self.transcript.parent.mkdir(parents=True)
        self.main_model("claude-sonnet-5-5")
        self.budget(week=window("onpace"))

    # --- fixtures
    def budget(self, week: Optional[dict] = None, five: Optional[dict] = None, tightest: Optional[str] = "week",
               status: str = "ok") -> None:
        write_json_atomic(paths.budget_file(), {
            "version": 2, "status": status, "observed_at": int(self.now), "written_at": int(self.now),
            "plan": None, "tightest": tightest, "decision_allowed": True, "upgrade_allowed": False,
            "windows": {"week": week, "five": five}})

    def main_model(self, *models: str) -> None:
        lines = [{"type": "user", "message": {"content": "hello"}}]
        lines += [{"type": "assistant", "message": {"id": f"m{i}", "model": m, "content": []}}
                  for i, m in enumerate(models)]
        self.transcript.write_text("\n".join(json.dumps(l) for l in lines) + "\n")

    def running_agent(self, agent_id: str, tool_use_id: str, finished: bool = False, age: float = 30) -> None:
        sub = self.transcript.with_suffix("") / "subagents"
        sub.mkdir(parents=True, exist_ok=True)
        meta = {"agentType": "x", "toolUseId": tool_use_id, "model": "haiku"}
        if finished:
            meta["finished"] = True
        (sub / f"agent-{agent_id}.meta.json").write_text(json.dumps(meta))
        log = sub / f"agent-{agent_id}.jsonl"
        log.write_text("{}\n")
        os.utime(log, (self.now - age, self.now - age))

    def payload(self, subagent_type: str = "general-purpose", model: Optional[str] = None,
                tool_use_id: str = "toolu_new", session: str = "sess-1") -> str:
        tool_input = {"subagent_type": subagent_type, "description": "d", "prompt": "secret task"}
        if model:
            tool_input["model"] = model
        return json.dumps({"session_id": session, "transcript_path": str(self.transcript), "cwd": str(self.cwd),
                           "permission_mode": "default", "hook_event_name": "PreToolUse", "tool_name": "Agent",
                           "tool_use_id": tool_use_id, "tool_input": tool_input})

    def run_guard(self, raw: Optional[str] = None, config: Optional[Config] = None, now: Optional[float] = None,
                  **payload: object) -> dict:
        out = guard.run(raw if raw is not None else self.payload(**payload), now=now or self.now,
                        config=config or Config(language="de"), user_agents=self.user_agents)
        return json.loads(out) if out else {}

    def decision(self, result: dict) -> str:
        if not result:
            return "none"
        specific = result["hookSpecificOutput"]
        self.assertEqual(specific["hookEventName"], "PreToolUse")
        self.assertNotIn("updatedInput", specific)
        return "ask" if specific.get("permissionDecision") == "ask" else "hint"


class DecisionTableTests(GuardTestCase):
    def test_unknown_early_and_disabled_do_nothing(self) -> None:
        self.budget(status="unknown")
        self.assertEqual(self.decision(self.run_guard(model="opus")), "none")
        self.budget(week=window("early"), tightest=None)
        self.assertEqual(self.decision(self.run_guard(model="opus")), "none")
        self.budget(week=window("ease", 110, 0.8))
        self.assertEqual(self.decision(self.run_guard(model="opus", config=Config(agent_guard_enabled=False))),
                         "none")

    def test_early_week_blocks_forecast_decisions_but_not_the_limit(self) -> None:
        self.budget(week=window("early"), five=window("ease", 130, 0.7), tightest="five")
        self.assertEqual(self.decision(self.run_guard(model="opus")), "none")
        self.budget(week=window("early"), five=window("limited", 100, 0.0, used=100), tightest="five")
        self.assertEqual(self.decision(self.run_guard(model="opus", tool_use_id="t2")), "ask")

    def test_high_forecast_not_tight_is_a_hint(self) -> None:
        self.budget(week=window("onpace", 93, 1.08, hint=True))
        result = self.run_guard(model="opus")
        self.assertEqual(self.decision(result), "hint")
        self.assertIn("93 %", result["hookSpecificOutput"]["additionalContext"])

    def test_calm_does_nothing(self) -> None:
        self.assertEqual(self.decision(self.run_guard(model="opus")), "none")

    def test_tight_with_opus_asks(self) -> None:
        self.budget(week=window("ease", 108, 0.9))
        result = self.run_guard(model="opus")
        self.assertEqual(self.decision(result), "ask")
        reason = result["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("108 %", reason)
        self.assertIn("opus", reason)

    def test_every_expensive_family_asks_when_tight(self) -> None:
        self.budget(week=window("ease", 108, 0.9))
        for model in ("claude-fable-1-0", "fable", "somevendor-model-9"):
            with self.subTest(model=model):
                result = self.run_guard(model=model, tool_use_id="t-" + model)
                self.assertEqual(self.decision(result), "ask")
                self.assertIn(guard.model_family(model), result["hookSpecificOutput"]["permissionDecisionReason"])

    def test_cheap_families_and_unknown_family_do_not_ask_for_the_model(self) -> None:
        self.budget(week=window("ease", 108, 0.9))
        for model in ("haiku", "claude-sonnet-5-5"):
            self.assertEqual(self.decision(self.run_guard(model=model, tool_use_id="t-" + model)), "hint")

    def test_tight_otherwise_is_a_hint(self) -> None:
        self.budget(week=window("ease", 108, 0.9))
        self.assertEqual(self.decision(self.run_guard(model="sonnet")), "hint")

    def test_missing_factor_is_a_plain_hyphen(self) -> None:
        self.budget(week=window("ease", 108, None))
        text = self.run_guard(model="sonnet")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Faktor -)", text)
        self.assertNotIn("\u2013", text)

    def test_without_dialog_the_question_becomes_a_hint(self) -> None:
        """Measured: in `claude -p` (CLAUDE_CODE_SESSION_ATTENDED=0) ask refuses the start, no dialog."""
        self.budget(week=window("ease", 108, 0.9))
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ATTENDED": "0"}):
            result = self.run_guard(model="opus")
        self.assertEqual(self.decision(result), "hint")
        text = result["hookSpecificOutput"]["additionalContext"]
        self.assertIn("108 %", text)
        self.assertIn("nachfragen", text)
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ATTENDED": "1"}):
            self.assertEqual(self.decision(self.run_guard(model="opus", tool_use_id="t2")), "ask")

    def test_limited_asks_even_for_haiku(self) -> None:
        self.budget(week=window("limited", 100, 0.0, used=100))
        result = self.run_guard(model="haiku")
        self.assertEqual(self.decision(result), "ask")
        self.assertIn("Limit", result["hookSpecificOutput"]["permissionDecisionReason"])

    def test_limited_five_hour_window_counts_too(self) -> None:
        self.budget(week=window("onpace"), five=window("limited", 100, 0.0, used=100), tightest="week")
        self.assertEqual(self.decision(self.run_guard(model="haiku")), "ask")

    def test_tightest_window_decides(self) -> None:
        self.budget(week=window("room", 70, 1.4), five=window("ease", 130, 0.7), tightest="five")
        result = self.run_guard(model="opus")
        self.assertEqual(self.decision(result), "ask")
        self.assertIn("5-h", result["hookSpecificOutput"]["permissionDecisionReason"])

    def test_stale_budget_is_unknown(self) -> None:
        self.budget(week=window("ease", 108, 0.9))
        self.assertEqual(self.decision(self.run_guard(model="opus", now=self.now + 3600)), "none")

    def test_other_tools_and_garbage_are_ignored(self) -> None:
        self.budget(week=window("limited", 100, 0.0, used=100))
        other = json.loads(self.payload())
        other["tool_name"] = "Bash"
        self.assertEqual(self.run_guard(raw=json.dumps(other)), {})
        self.assertEqual(self.run_guard(raw="not json"), {})
        self.assertEqual(self.run_guard(raw=""), {})


class EffectiveModelTests(GuardTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.budget(week=window("ease", 108, 0.9))

    def test_role_without_model_inherits_the_main_session(self) -> None:
        self.main_model("claude-opus-5-5")
        (self.user_agents / "adversary.md").write_text("---\nname: adversary\ndescription: x\n---\nbody\n")
        self.assertEqual(self.decision(self.run_guard(subagent_type="adversary")), "ask")

    def test_no_model_and_general_purpose_inherits(self) -> None:
        self.main_model("claude-opus-5-5")
        self.assertEqual(self.decision(self.run_guard()), "ask")
        self.main_model("claude-sonnet-5-5")
        self.assertEqual(self.decision(self.run_guard(tool_use_id="toolu_2")), "hint")

    def test_synthetic_last_entry_is_skipped(self) -> None:
        self.main_model("claude-opus-5-5", "<synthetic>")
        self.assertEqual(self.decision(self.run_guard()), "ask")

    def test_a_transcript_line_nested_too_deeply_is_skipped(self) -> None:
        self.main_model("claude-opus-5-5")
        with Path(self.transcript).open("a") as handle:
            handle.write('{"model": ' + "[" * 100000 + "\n")
        self.assertEqual(guard.main_session_model(str(self.transcript)), "claude-opus-5-5")

    def test_explore_is_haiku(self) -> None:
        self.main_model("claude-opus-5-5")
        self.assertEqual(self.decision(self.run_guard(subagent_type="Explore")), "hint")

    def test_role_file_model_wins_over_main_session(self) -> None:
        self.main_model("claude-haiku-5-5")
        (self.user_agents / "verify.md").write_text("---\nname: verify\nmodel: opus\n---\n")
        self.assertEqual(self.decision(self.run_guard(subagent_type="verify")), "ask")

    def test_project_role_file_before_user_file(self) -> None:
        (self.user_agents / "verify.md").write_text("---\nmodel: opus\n---\n")
        (self.cwd / ".claude" / "agents" / "verify.md").write_text("---\nmodel: 'haiku'\n---\n")
        self.assertEqual(self.decision(self.run_guard(subagent_type="verify")), "hint")

    def test_user_agents_follow_claude_config_dir(self) -> None:
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root / "cfg")}):
            self.assertEqual(guard.user_agents_dir(), self.root / "cfg" / "agents")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": ""}):
            self.assertEqual(guard.user_agents_dir(), Path.home() / ".claude" / "agents")

    def test_project_dir_wins_over_a_changed_cwd(self) -> None:
        (self.cwd / ".claude" / "agents" / "verify.md").write_text("---\nmodel: opus\n---\n")
        sub = self.cwd / "tests"
        sub.mkdir()
        payload = json.loads(self.payload(subagent_type="verify"))
        payload["cwd"] = str(sub)  # the session cd'ed into a subfolder
        with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(self.cwd)}):
            self.assertEqual(self.decision(self.run_guard(raw=json.dumps(payload))), "ask")

    def test_call_model_wins(self) -> None:
        (self.user_agents / "verify.md").write_text("---\nmodel: haiku\n---\n")
        self.assertEqual(self.decision(self.run_guard(subagent_type="verify", model="opus")), "ask")

    def test_unknown_family(self) -> None:
        self.main_model("claude-opus-5-5")
        self.assertEqual(self.decision(self.run_guard(subagent_type="egm:egm-design")), "hint")
        self.budget(week=window("limited", 100, 0.0, used=100))
        self.assertEqual(self.decision(self.run_guard(subagent_type="egm:egm-design", tool_use_id="t2")), "ask")


class RoleFileTests(GuardTestCase):
    def role_path(self) -> Path:
        return self.cwd / ".claude" / "agents" / "evil.md"

    def test_symlink_to_dev_zero_ends_fast_and_is_ignored(self) -> None:
        self.role_path().symlink_to("/dev/zero")
        self.budget(week=window("ease", 108, 0.9))
        started = time.time()
        result = self.run_guard(subagent_type="evil")
        self.assertLess(time.time() - started, 5)
        self.assertEqual(self.decision(result), "hint")  # no role file: family unknown, only tightness
        self.assertEqual(guard.effective_model({"subagent_type": "evil"}, str(self.cwd), None, self.user_agents), None)

    def test_fifo_is_ignored_without_blocking(self) -> None:
        os.mkfifo(self.role_path())
        started = time.time()
        self.assertEqual(guard.effective_model({"subagent_type": "evil"}, str(self.cwd), None, self.user_agents), None)
        self.assertLess(time.time() - started, 5)

    def test_only_the_head_of_a_large_file_is_read(self) -> None:
        self.role_path().write_text("---\nmodel: haiku\n---\n" + "x" * 1_000_000)
        self.assertEqual(guard.effective_model({"subagent_type": "evil"}, str(self.cwd), None, self.user_agents),
                         "haiku")
        self.role_path().write_text("---\n" + "# filler\n" * 3000 + "model: haiku\n---\n")  # model beyond 8 KiB
        self.main_model("claude-sonnet-5-5")
        self.assertEqual(guard.effective_model({"subagent_type": "evil"}, str(self.cwd), str(self.transcript),
                                               self.user_agents), "claude-sonnet-5-5")


class ParallelTests(GuardTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.budget(week=window("ease", 108, 0.9))

    def test_second_start_in_one_message_sees_the_first(self) -> None:
        self.running_agent("a1", "toolu_running")
        self.assertEqual(self.decision(self.run_guard(model="haiku", tool_use_id="toolu_A")), "hint")  # counts 1
        self.assertEqual(self.decision(self.run_guard(model="haiku", tool_use_id="toolu_B")), "ask")   # counts 2

    def test_finished_and_orphaned_agents_do_not_count(self) -> None:
        self.running_agent("a1", "toolu_1", finished=True)
        self.running_agent("a2", "toolu_2", age=11 * 60)
        self.assertEqual(self.decision(self.run_guard(model="haiku", tool_use_id="toolu_A")), "hint")
        self.assertEqual(self.decision(self.run_guard(model="haiku", tool_use_id="toolu_B")), "hint")

    def test_logged_start_with_meta_json_counts_once(self) -> None:
        self.assertEqual(self.decision(self.run_guard(model="haiku", tool_use_id="toolu_A")), "hint")
        self.running_agent("a1", "toolu_A")  # the start from the log now has its meta.json
        self.assertEqual(self.decision(self.run_guard(model="haiku", tool_use_id="toolu_B")), "hint")  # 1, not 2

    def test_log_entry_older_than_a_minute_does_not_count(self) -> None:
        self.running_agent("a1", "toolu_running")
        self.run_guard(model="haiku", tool_use_id="toolu_A", now=self.now - 61)
        self.assertEqual(self.decision(self.run_guard(model="haiku", tool_use_id="toolu_B")), "hint")

    def test_counting_happens_under_the_lock(self) -> None:
        """A parallel hook holding the lock appends its start; this hook must see it after the lock is free."""
        import fcntl
        import threading
        self.running_agent("a1", "toolu_running")
        log = paths.guard_log_file()
        results = []
        with open(log.with_name(log.name + ".lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            worker = threading.Thread(target=lambda: results.append(
                self.run_guard(model="haiku", tool_use_id="toolu_B")))
            worker.start()
            time.sleep(0.15)
            with open(log, "a") as handle:  # the other hook's start, written inside its locked section
                handle.write(json.dumps({"ts": self.now, "session_id": "sess-1", "toolUseId": "toolu_A"}) + "\n")
            fcntl.flock(lock, fcntl.LOCK_UN)
            worker.join(5)
        self.assertEqual(self.decision(results[0]), "ask")  # 1 running + 1 parallel start

    def test_lock_timeout_still_decides(self) -> None:
        import fcntl
        log = paths.guard_log_file()
        with open(log.with_name(log.name + ".lock"), "a") as lock, \
                mock.patch.object(locking, "LOCK_WAIT_SECONDS", 0.05):
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.budget(week=window("limited", 100, 0.0, used=100))
            self.assertEqual(self.decision(self.run_guard(model="haiku")), "ask")

    def test_broken_log_still_decides(self) -> None:
        self.budget(week=window("limited", 100, 0.0, used=100))
        with mock.patch.object(guard, "read_jsonl", side_effect=OSError("disk full")):
            self.assertEqual(self.decision(self.run_guard(model="haiku")), "ask")

    def test_other_session_does_not_count(self) -> None:
        self.running_agent("a1", "toolu_running")
        self.run_guard(model="haiku", tool_use_id="toolu_A", session="other")
        self.assertEqual(self.decision(self.run_guard(model="haiku", tool_use_id="toolu_B")), "hint")


class GuardLogTests(GuardTestCase):
    def entries(self) -> list:
        return [json.loads(l) for l in paths.guard_log_file().read_text().splitlines() if l.strip()]

    def test_entry_without_content(self) -> None:
        self.main_model("claude-opus-5-5")
        self.run_guard(subagent_type="general-purpose", tool_use_id="toolu_A")
        entry = self.entries()[-1]
        self.assertEqual((entry["toolUseId"], entry["family"], entry["level"], entry["session_id"]),
                         ("toolu_A", "opus", "onpace", "sess-1"))
        self.assertEqual(entry["model"], "claude-opus-5-5")
        self.assertNotIn("secret", paths.guard_log_file().read_text())

    def test_early_week_logs_the_week_level_not_ok(self) -> None:
        # status ok, but no window counts yet (tightest None): the week row still says "early"
        self.budget(week=window("early", factor=None), tightest=None)
        self.run_guard(tool_use_id="toolu_A")
        entry = self.entries()[-1]
        self.assertEqual(entry["level"], "early")
        self.assertIsNone(entry["factor"])

    def test_unknown_budget_logs_its_status(self) -> None:
        self.budget(week=None, tightest=None, status="unknown")
        self.run_guard(tool_use_id="toolu_A")
        self.assertEqual(self.entries()[-1]["level"], "unknown")

    def test_old_lines_are_pruned(self) -> None:
        old = {"ts": self.now - 36 * 86400, "session_id": "s", "toolUseId": "old"}
        recent = {"ts": self.now - 34 * 86400, "session_id": "s", "toolUseId": "recent"}
        paths.guard_log_file().write_text(json.dumps(old) + "\n" + json.dumps(recent) + "\n")
        self.run_guard(tool_use_id="toolu_A")
        self.assertEqual([e["toolUseId"] for e in self.entries()], ["recent", "toolu_A"])

    def test_decision_none_is_logged(self) -> None:
        self.run_guard(tool_use_id="toolu_A")
        self.assertEqual(self.entries()[-1]["decision"], "none")

    def test_decision_hint_is_logged(self) -> None:
        self.budget(week=window("onpace", 93, 1.08, hint=True))
        self.run_guard(tool_use_id="toolu_A")
        self.assertEqual(self.entries()[-1]["decision"], "hint")

    def test_decision_ask_is_logged(self) -> None:
        self.budget(week=window("ease", 108, 0.9))
        self.run_guard(model="opus", tool_use_id="toolu_A")
        self.assertEqual(self.entries()[-1]["decision"], "ask")

    def test_ask_without_dialog_is_logged_as_ask_unattended(self) -> None:
        self.budget(week=window("ease", 108, 0.9))
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ATTENDED": "0"}):
            result = self.run_guard(model="opus", tool_use_id="toolu_A")
        self.assertEqual(self.decision(result), "hint")
        self.assertEqual(self.entries()[-1]["decision"], "ask_unattended")

    def test_one_line_per_start(self) -> None:
        self.budget(week=window("ease", 108, 0.9))
        self.run_guard(model="opus", tool_use_id="toolu_A")
        self.assertEqual(len(self.entries()), 1)

    def test_parallel_start_decides_with_the_logged_sibling_and_logs_it(self) -> None:
        """The third start counts the two before it (log); its own line carries the decision made with that count."""
        self.budget(week=window("ease", 108, 0.9))
        self.run_guard(model="sonnet", tool_use_id="toolu_A")
        self.run_guard(model="sonnet", tool_use_id="toolu_B")
        result = self.run_guard(model="sonnet", tool_use_id="toolu_C")
        self.assertEqual(self.decision(result), "ask")  # 2 logged siblings reach the parallel threshold
        self.assertEqual([e["decision"] for e in self.entries()], ["hint", "hint", "ask"])

    def test_failed_log_write_decides_once_and_keeps_the_output(self) -> None:
        self.budget(week=window("ease", 108, 0.9))
        expected = self.run_guard(model="opus", tool_use_id="toolu_A")
        paths.guard_log_file().unlink()
        real_open, real_decide, calls = open, guard.decide, []

        def failing_open(file, mode="r", *args, **kwargs):
            if str(file) == str(paths.guard_log_file()) and "a" in mode:
                raise OSError("disk full")
            return real_open(file, mode, *args, **kwargs)

        def counting_decide(*args, **kwargs):
            calls.append(1)
            return real_decide(*args, **kwargs)

        with mock.patch("builtins.open", failing_open), mock.patch.object(guard, "decide", counting_decide):
            result = self.run_guard(model="opus", tool_use_id="toolu_A")
        self.assertEqual(result, expected)
        self.assertEqual(len(calls), 1)

    def test_pruning_runs_at_most_once_a_day(self) -> None:
        self.run_guard(tool_use_id="toolu_A")  # prunes, sets the marker
        old = {"ts": self.now - 36 * 86400, "session_id": "s", "toolUseId": "old"}
        with paths.guard_log_file().open("a") as handle:
            handle.write(json.dumps(old) + "\n")
        self.run_guard(tool_use_id="toolu_B", now=self.now + 3600)
        self.assertIn("old", [e["toolUseId"] for e in self.entries()])
        self.run_guard(tool_use_id="toolu_C", now=self.now + 86400 + 60)
        self.assertNotIn("old", [e["toolUseId"] for e in self.entries()])

    def test_disabled_guard_writes_nothing(self) -> None:
        self.run_guard(config=Config(agent_guard_enabled=False))
        self.assertFalse(paths.guard_log_file().exists())


class CommandTests(GuardTestCase):
    def run_cli(self, *extra_env: str, stdin: str = "") -> subprocess.CompletedProcess:
        env = dict(os.environ, TOKENTEMPO_HOME=self._tmp.name)
        for item in extra_env:
            key, _, value = item.partition("=")
            env[key] = value
        return subprocess.run([sys.executable, str(CLI), "guard"], input=stdin, capture_output=True, text=True,
                              env=env, timeout=20)

    def test_command_asks_when_limited(self) -> None:
        self.budget(week=window("limited", 100, 0.0, used=100))
        done = self.run_cli(stdin=self.payload(model="haiku"))
        self.assertEqual(done.returncode, 0)
        self.assertEqual(json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_broken_import_exits_zero_silently(self) -> None:
        broken = Path(self._tmp.name) / "broken"
        (broken / "tokentempo").mkdir(parents=True)
        (broken / "tokentempo" / "__init__.py").write_text("raise ImportError('broken on purpose')\n")
        cli_copy = broken / "cli.py"
        cli_copy.write_text(CLI.read_text())
        env = dict(os.environ, TOKENTEMPO_HOME=self._tmp.name)
        done = subprocess.run([sys.executable, str(cli_copy), "guard"], input=self.payload(), capture_output=True,
                              text=True, env=env, timeout=20)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_hook_command_with_missing_binary_exits_zero(self) -> None:
        command = "B='/nonexistent/tokentempo'; [ -x \"$B\" ] || exit 0; \"$B\" guard || exit 0"
        done = subprocess.run(["/bin/sh", "-c", command], input="{}", capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout), (0, ""))
