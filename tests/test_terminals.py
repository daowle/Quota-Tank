"""터미널 답변 알림: 실행 중인 Claude Code 세션 파일을 읽어 답변이 끝난 곳을 알린다. 임시 폴더의 가짜 세션 파일만 쓴다."""
import ast
import json
import math
import re
import tempfile
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ast.parse((ROOT / "widget.py").read_text(encoding="utf-8"))


def load(names, **ns):
    body = [n for n in SOURCE.body if getattr(n, "name", "") in names
            or isinstance(n, ast.Assign) and any(getattr(t, "id", "") in names for t in n.targets)]
    exec(compile(ast.Module(body=body, type_ignores=[]), "widget.py", "exec"), ns)
    return ns


def method(cls, name):
    node = next(n for n in SOURCE.body if isinstance(n, ast.ClassDef) and n.name == cls)
    return next(n for n in node.body if getattr(n, "name", "") == name)


class StopLoop(Exception):
    pass


class TerminalsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.ns = load({"claude_terminals", "term_finished", "term_message", "task_text", "TERM_CONFIRM", "TERM_MAX"},
                       json=json, re=re, Path=Path, finite=lambda v, lo, hi: type(v) in (int, float) and math.isfinite(v) and lo <= v <= hi, CLAUDE_DIR=self.dir, session_alive=lambda pid, start: True)

    def tearDown(self):
        self.tmp.cleanup()

    def session(self, pid, **kw):
        s = {"pid": pid, "sessionId": f"s{pid}", "cwd": rf"C:\work\proj{pid}", "procStart": "1", "kind": "interactive",
             "entrypoint": "cli", "name": f"proj{pid}-ab", "status": "busy", "statusUpdatedAt": 1_000_000, **kw}
        (self.dir / f"{pid}.json").write_text(json.dumps(s), encoding="utf-8")

    def terms(self, alive=lambda pid, start: True):
        return self.ns["claude_terminals"](self.dir, alive)

    def test_reads_name_folder_state_and_time(self):
        self.session(2, status="idle", statusUpdatedAt=1_700_000_000_000, cwd="/Users/me/site/")
        self.session(1)
        self.assertEqual(self.terms(), [
            {"id": "1:s1", "name": "proj1-ab", "folder": "proj1", "state": "busy", "since": 1000.0},
            {"id": "2:s2", "name": "proj2-ab", "folder": "site", "state": "idle", "since": 1_700_000_000.0}])

    def test_skips_dead_non_interactive_statusless_and_broken_files(self):
        self.session(1)
        self.session(2, kind="print")
        self.session(3, status=None)
        self.session(4)
        (self.dir / "5.json").write_text("{", encoding="utf-8")
        (self.dir / "6.abcdef.key").write_text("secret", encoding="utf-8")  # 옆의 .key 파일은 열지 않는다
        opened = []
        real = Path.read_text
        with mock.patch.object(Path, "read_text", lambda p, *a, **k: opened.append(p.name) or real(p, *a, **k)):
            ids = [t["id"] for t in self.terms(alive=lambda pid, start: pid != 4)]
        self.assertEqual(ids, ["1:s1"])
        self.assertTrue(all(n.endswith(".json") for n in opened))

    def test_unknown_status_and_missing_name(self):
        self.session(1, status="waiting", name="", statusUpdatedAt="x")
        t = self.terms()[0]
        self.assertEqual((t["state"], t["name"], t["since"]), ("other", "proj1", 0))

    def test_infinite_time_and_bad_pid_are_dropped(self):
        (self.dir / "1.json").write_text('{"pid": 1, "kind": "interactive", "status": "idle", "statusUpdatedAt": Infinity}', encoding="utf-8")
        self.session(0)
        self.session(-1)
        self.assertEqual([(t["id"], t["since"]) for t in self.terms()], [("1:", 0)])

    def test_notifies_once_after_busy_turns_idle(self):
        f, watch = self.ns["term_finished"], set()
        busy = {"id": "a", "name": "a", "state": "busy", "since": 100}
        self.assertEqual(f(watch, [busy], 101), [])
        idle = dict(busy, state="idle", since=110)
        self.assertEqual(f(watch, [idle], 111), [])  # 잠깐 idle 인 것은 기다린다
        self.assertEqual(f(watch, [idle], 112), [idle])
        self.assertEqual(f(watch, [idle], 120), [])  # 한 번만

    def test_already_idle_or_closed_sessions_are_not_announced(self):
        f, watch = self.ns["term_finished"], set()
        self.assertEqual(f(watch, [{"id": "a", "name": "a", "state": "idle", "since": 0}], 100), [])
        f(watch, [{"id": "b", "name": "b", "state": "busy", "since": 0}], 100)
        f(watch, [], 101)  # 세션이 닫혔다
        self.assertEqual(watch, set())

    def test_message(self):
        m = self.ns["term_message"]
        self.assertEqual(m([{"name": "site-1a"}]), "site-1a 터미널 답변이 끝났어요")
        self.assertEqual(m([{"name": "a"}, {"name": "b"}]), "답변이 끝난 터미널 2개: a, b")
        one = [{"id": "x", "name": "meokcap"}]
        self.assertEqual(m(one, {"x": {"task": 3.4}}), "meokcap 터미널 답변이 끝났어요 · 이번 작업 3%")
        self.assertEqual(m(one, {"x": {"task": 0.2}}), "meokcap 터미널 답변이 끝났어요 · 이번 작업 1% 미만")
        self.assertEqual(m(one, {"x": {"task": None}}), "meokcap 터미널 답변이 끝났어요")


class TermLoopTest(unittest.TestCase):
    def run_loop(self, steps, enabled=True, sound_on=True):
        """steps: 2초마다 claude_terminals 가 돌려줄 목록. 다 쓰면 멈춘다."""
        ns = load({"term_finished", "term_message", "task_text", "TERM_CONFIRM", "TERM_USE_EVERY"})
        clock = iter(range(1000, 2000, 10))
        feed, ticks = list(steps), [len(steps)]

        def terms():
            return feed.pop(0)

        def tick(_):
            if not ticks[0]:
                raise StopLoop
            ticks[0] -= 1
        sound = mock.Mock()
        ns.update(claude_terminals=terms, play_term_sound=sound, time=SimpleNamespace(sleep=tick, time=lambda: next(clock)))
        exec(compile(ast.Module(body=[method("WebWidget", "term_loop")], type_ignores=[]), "widget.py", "exec"), ns)
        self_ = SimpleNamespace(cfg={"term_alert": enabled, "term_sound": sound_on}, terms=[], tray_notify=mock.Mock(), sound=sound,
                                focus_term=mock.Mock(), term_use=mock.Mock(return_value={"a": {"pct": 3.0, "usd": 1.0, "span": "주간"}}))
        with self.assertRaises(StopLoop):
            ns["term_loop"](self_)
        return self_

    def test_loop_notifies_with_session_name(self):
        busy = [{"id": "a", "name": "site-1a", "state": "busy", "since": 990}]
        idle = [dict(busy[0], state="idle", since=995)]
        w = self.run_loop([busy, idle])
        w.tray_notify.assert_called_once()
        msg, on_click = w.tray_notify.call_args.args
        self.assertEqual(msg, "site-1a 터미널 답변이 끝났어요")
        on_click()  # 알림을 누르면 그 세션의 터미널로
        w.focus_term.assert_called_once_with(idle[0])
        w.sound.assert_called_once_with()
        self.assertEqual(w.terms, [dict(idle[0], done=1010, use={"pct": 3.0, "usd": 1.0, "span": "주간"}, task=None)])  # 알린 시각: 화면이 그 점을 반짝인다

    def test_sound_can_be_turned_off_and_flash_mark_is_forgotten_when_closed(self):
        busy = [{"id": "a", "name": "a", "state": "busy", "since": 990}]
        idle = [dict(busy[0], state="idle", since=995)]
        w = self.run_loop([busy, idle, []], sound_on=False)
        w.tray_notify.assert_called_once()
        w.sound.assert_not_called()
        self.assertEqual(w.terms, [])

    def test_off_reads_nothing_and_shows_nothing(self):
        w = self.run_loop([[{"id": "a", "name": "a", "state": "busy", "since": 0}]] * 3, enabled=False)
        w.tray_notify.assert_not_called()
        self.assertEqual(w.terms, [])


def usage_row(t, out=1000):
    """비용 집계 행: [날짜, 모델, 입력, 출력, 캐시읽기, 캐시쓰기5분, 캐시쓰기1시간, 시각]."""
    return ["2026-12-08", "claude-sonnet-4-5", 0, out, 0, 0, 0, t]


class SessionUsageTest(unittest.TestCase):
    """세션별 사용량: 그 세션의 기록 파일만, 지금 창(5시간, 없으면 주간) 안의 응답만 센다."""

    def setUp(self):
        import share
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ns = load({"SESSION_ID", "term_session", "session_files", "session_rows", "usage_window", "term_usage", "TERM_RATE_SEC", "pick_window", "console_owner", "CONSOLE_HOSTS", "WALK_STOP"},
                       re=re, share=share, CLAUDE_DIR=self.root,
                       finite=lambda v, lo, hi: type(v) in (int, float) and math.isfinite(v) and lo <= v <= hi,
                       price_of=lambda model, prices=None: (3, 15, 0.3, 3.75, 6))

    def tearDown(self):
        self.tmp.cleanup()

    def test_term_id_and_session_files(self):
        ts = self.ns["term_session"]
        self.assertEqual(ts("123:abcd-1234-ef"), (123, "abcd-1234-ef"))
        self.assertEqual(ts("123:../x*"), (123, None))
        self.assertEqual(ts("123:agent_ab12"), (123, "agent_ab12"))
        self.assertEqual(ts("x:abcdabcd"), (None, None))
        sid = "abcd1234-0000"
        proj = self.root / "projects" / "C--work"
        (proj / sid / "subagents").mkdir(parents=True)
        for f in (proj / f"{sid}.jsonl", proj / sid / "subagents" / "agent-1.jsonl", proj / "other-session.jsonl"):
            f.write_text("", encoding="utf-8")
        found = sorted(f.name for f in self.ns["session_files"](sid))
        self.assertEqual(found, ["abcd1234-0000.jsonl", "agent-1.jsonl"])
        self.assertEqual(self.ns["session_files"]("*"), [])

    def test_session_rows_rescans_only_changed_files(self):
        sid = "abcd1234-0000"
        proj = self.root / "projects" / "C--work"
        proj.mkdir(parents=True)
        (proj / f"{sid}.jsonl").write_text("x", encoding="utf-8")
        scan = mock.Mock(return_value={"m1": usage_row(100)})
        self.ns["_scan_claude_file"] = scan
        memo = {}
        self.assertEqual(self.ns["session_rows"](sid, memo), {"m1": usage_row(100)})
        self.ns["session_rows"](sid, memo)
        self.assertEqual(scan.call_count, 1)

    def test_window_prefers_5h_then_week(self):
        w = self.ns["usage_window"]
        now = 100000
        self.assertEqual(w({"src": "live", "r5": now + 60, "u5": 30, "rw": now + 9, "uw": 40}, now)[2:], ("h5", "5시간"))
        self.assertEqual(w({"src": "live", "has5": False, "rw": now + 60, "uw": 40}, now), (now + 60 - 7 * 86400, 40, "week", "주간"))
        self.assertEqual(w({"src": "live", "r5": None, "rw": now + 60, "uw": 40}, now)[3], "주간")  # 5시간 창 시작 전
        self.assertIsNone(w({"src": "log", "r5": now + 60}, now))
        self.assertIsNone(w(None, now))

    def test_usage_is_share_of_window_and_capped(self):
        now = 1000000
        d = {"src": "live", "plan": "Max", "has5": False, "rw": now + 3600, "uw": 20}
        rows = {"s1-aaaaaaaa": {"a": usage_row(now - 100, 1_000_000), "old": usage_row(now - 8 * 86400, 1_000_000)},
                "s2-bbbbbbbb": {"b": usage_row(now - 50, 100_000_000)}}
        terms = [{"id": "1:s1-aaaaaaaa"}, {"id": "2:s2-bbbbbbbb"}, {"id": "3:bad*id"}]
        out = self.ns["term_usage"](terms, lambda sid: rows[sid], d, {}, "max5", None, now)
        self.assertEqual(out["1:s1-aaaaaaaa"]["usd"], 15.0)  # 출력 100만 토큰 × $15, 창 밖 응답은 빼고
        self.assertEqual(out["1:s1-aaaaaaaa"]["span"], "주간")
        self.assertAlmostEqual(out["1:s1-aaaaaaaa"]["pct"], round(15 * 0.19 / 5, 1))
        self.assertEqual(out["2:s2-bbbbbbbb"]["pct"], 20)  # 창 사용률보다 크게는 보이지 않는다
        self.assertNotIn("3:bad*id", out)
        self.assertEqual(self.ns["term_usage"](terms, lambda sid: {}, {"src": "log"}, {}, "auto", None, now), {})

    def test_rate_and_task_share(self):
        now = 1000000
        d = {"src": "live", "plan": "Max", "has5": False, "rw": now + 3600, "uw": 90}
        rows = {"s1-aaaaaaaa": {"old": usage_row(now - 7200, 1_000_000), "new": usage_row(now - 600, 1_000_000)}}
        out = self.ns["term_usage"]([{"id": "1:s1-aaaaaaaa"}], lambda sid: rows[sid], d, {}, "max5", None, now,
                                    {"1:s1-aaaaaaaa": now - 1200})["1:s1-aaaaaaaa"]
        k = 0.19 / 5
        self.assertAlmostEqual(out["rate"], round(15 * k * 2, 1))  # 최근 30분에 $15 → 시간당 두 배
        self.assertAlmostEqual(out["task"], round(15 * k, 1))  # 작업 시작(20분 전) 뒤 응답만
        none = self.ns["term_usage"]([{"id": "1:s1-aaaaaaaa"}], lambda sid: rows[sid], d, {}, "max5", None, now)
        self.assertIsNone(none["1:s1-aaaaaaaa"]["task"])

    def test_pick_window_walks_up_to_terminal_and_prefers_folder(self):
        pick = self.ns["pick_window"]
        procs = {10: (9, "claude.exe"), 9: (8, "pwsh.exe"), 8: (7, "node.exe"), 7: (1, "code.exe")}  # claude → 셸 → pty 도우미 → VS Code
        windows = [(501, 7, "notes - Visual Studio Code"), (502, 7, "window-widget - Visual Studio Code"), (600, 3, "다른 앱")]
        self.assertEqual(pick(10, procs, windows, "window-widget"), 502)
        self.assertEqual(pick(10, procs, windows, "없는폴더"), 501)
        self.assertIsNone(pick(10, {10: (9, "a.exe"), 9: (10, "b.exe")}, windows))  # 부모가 돌고 돌아도 멈춘다
        self.assertEqual(pick(3, {}, windows), 600)

    def test_console_owner_picks_the_session_window_among_many(self):
        own = self.ns["console_owner"]
        procs = {10: (9, "claude.exe"), 9: (7, "pwsh.exe"), 20: (19, "claude.exe"), 19: (7, "pwsh.exe"),
                 7: (3, "windowsterminal.exe"), 3: (1, "svchost.exe")}
        pseudo = {9: 901, 19: 902}  # 같은 Windows Terminal 프로세스의 두 창
        self.assertEqual(own(10, procs, pseudo), 901)
        self.assertEqual(own(20, procs, pseudo), 902)
        self.assertIsNone(own(10, procs, {}))
        self.assertIsNone(own(10, procs, {3: 999}))  # 서비스 프로세스에서 멈춘다

    def test_pick_window_finds_classic_console_and_stops_at_explorer(self):
        pick = self.ns["pick_window"]
        procs = {10: (9, "claude.exe"), 9: (5, "cmd.exe"), 11: (9, "conhost.exe"), 5: (4, "explorer.exe")}
        windows = [(700, 11, "명령 프롬프트 - claude"), (800, 5, "문서")]
        self.assertEqual(pick(10, procs, windows), 700)  # 셸의 콘솔 호스트 창
        self.assertIsNone(pick(10, procs, [(800, 5, "문서")]))  # 탐색기 창은 고르지 않는다


class FocusTerminalTest(unittest.TestCase):
    def make(self, terms, ok=True):
        ns = load({"Api"}, MAC=False)
        ns["term_session"] = lambda tid: (int(tid.split(":")[0]), None)
        ns["focus_terminal_window"] = mock.Mock(return_value=ok)
        api = ns["Api"].__new__(ns["Api"])
        api._app = SimpleNamespace(terms=terms)
        return api, ns["focus_terminal_window"]

    def test_only_listed_sessions_are_focused(self):
        api, focus = self.make([{"id": "42:abc", "folder": "site"}])
        self.assertEqual(api.focus_terminal("42:abc"), {"ok": True})
        focus.assert_called_once_with(42, "site")
        for bad in ("43:abc", 42, None, "x" * 200):
            self.assertIn("error", api.focus_terminal(bad))
        self.assertEqual(focus.call_count, 1)

    def test_reports_missing_window(self):
        api, _ = self.make([{"id": "42:abc", "folder": ""}], ok=False)
        self.assertEqual(api.focus_terminal("42:abc"), {"error": "터미널 창을 찾지 못했어요"})


@unittest.skipUnless(sys.platform == "win32", "트레이 알림 클릭은 윈도우(pystray win32) 전용")
class NotifyClickTest(unittest.TestCase):
    """윈도우 알림을 누르면(NIN_BALLOONUSERCLICK) 마지막 알림의 할 일을 한 번만, 오래된 알림이면 하지 않는다."""

    def setUp(self):
        import threading
        self.clock = [1000.0]
        self.ns = load({"NIN_BALLOONHIDE", "NIN_BALLOONTIMEOUT", "NIN_BALLOONUSERCLICK", "NOTIFY_CLICK_TTL"}, MAC=False)
        exec(compile(ast.Module(body=[method("WebWidget", "hook_notify_click"), method("WebWidget", "tray_notify")],
                                type_ignores=[]), "widget.py", "exec"), self.ns)
        self.ns["threading"] = SimpleNamespace(Thread=lambda target, daemon: SimpleNamespace(start=target))
        self.ns["time"] = SimpleNamespace(time=lambda: self.clock[0])
        self.original = mock.Mock(return_value=7)
        from pystray._util import win32
        self.wm = win32.WM_NOTIFY
        self.w = SimpleNamespace(_notify_click=None, _notify_lock=threading.Lock(),
                                 tray=SimpleNamespace(_message_handlers={self.wm: self.original}, _message=mock.Mock()))
        self.ns["hook_notify_click"](self.w)
        self.on = self.w.tray._message_handlers[self.wm]

    def test_click_runs_last_action_once(self):
        act = mock.Mock()
        self.ns["tray_notify"](self.w, "끝났어요", act)
        self.assertEqual(self.on(0, 0x405), 0)
        self.on(0, 0x405)
        act.assert_called_once_with()
        self.original.assert_not_called()

    def test_late_hide_keeps_new_action_but_old_or_replaced_notice_does_nothing(self):
        act, old = mock.Mock(), mock.Mock()
        self.ns["tray_notify"](self.w, "a", old)
        self.ns["tray_notify"](self.w, "b", act)
        self.assertEqual(self.on(0, 0x403), 7)  # 앞 알림의 늦은 사라짐 신호: 새 할 일을 지우지 않는다
        self.on(0, 0x405)
        act.assert_called_once_with()
        old.assert_not_called()
        self.ns["tray_notify"](self.w, "c", act)
        self.clock[0] += 601  # 오래된 알림
        self.on(0, 0x405)
        self.ns["tray_notify"](self.w, "d", act)
        self.ns["tray_notify"](self.w, "리셋 알림")  # 할 일 없는 새 알림
        self.on(0, 0x405)
        self.assertEqual(act.call_count, 1)
        self.on(0, 0x202)  # 다른 메시지(왼쪽 클릭)는 그대로 넘긴다
        self.original.assert_called_with(0, 0x202)


class FocusTermTest(unittest.TestCase):
    def test_closed_session_is_not_focused(self):
        ns = load(set(), MAC=False)
        exec(compile(ast.Module(body=[method("WebWidget", "focus_term")], type_ignores=[]), "widget.py", "exec"), ns)
        ns["term_session"] = lambda tid: (42, None)
        ns["focus_terminal_window"] = focus = mock.Mock()
        w = SimpleNamespace(terms=[{"id": "42:abc"}])
        ns["focus_term"](w, {"id": "42:abc", "folder": "site"})
        ns["focus_term"](w, {"id": "43:old", "folder": "x"})
        focus.assert_called_once_with(42, "site")


class SetOptionTest(unittest.TestCase):
    """위젯 메뉴의 알림 설정: 정해진 다섯 이름과 불리언만 받는다."""

    def setUp(self):
        self.ns = load({"Api"}, MAC=False)
        self.ns.update(save_config=mock.Mock(), play_term_sound=mock.Mock(), on_main=mock.Mock())
        self.api = self.ns["Api"].__new__(self.ns["Api"])
        self.cfg = {"term_alert": True, "status_check": True, "poll_sec": 300}
        self.api._app = SimpleNamespace(cfg=self.cfg, tray=None)

    def test_rejects_other_keys_and_non_bool(self):
        for name, value in (("poll_sec", True), ("prices", True), ("term_alert", 1), ("term_alert", "true"), (["term_alert"], True)):
            self.assertIn("error", self.api.set_option(name, value))
        self.assertEqual(self.cfg, {"term_alert": True, "status_check": True, "poll_sec": 300})
        self.ns["save_config"].assert_not_called()

    def test_sets_allowed_option(self):
        self.assertEqual(self.api.set_option("status_check", False), {"ok": True})
        self.assertFalse(self.cfg["status_check"])
        self.ns["save_config"].assert_called_once_with(self.cfg)


class WiringTest(unittest.TestCase):
    def test_default_on_and_in_tray_menu_and_state(self):
        text = (ROOT / "widget.py").read_text(encoding="utf-8")
        self.assertIn('"term_alert": True, "term_sound": True', text)
        self.assertIn("self.toggle_term_sound()", text)
        self.assertIn("self.toggle_term_alert()", text)
        self.assertIn('"terms": [dict(t) for t in self.terms]', text)
        self.assertIn("target=self.term_loop", text)


if __name__ == "__main__":
    unittest.main()
