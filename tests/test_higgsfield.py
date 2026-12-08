"""Higgsfield 크레딧. 실제 CLI·계정·네트워크는 쓰지 않는다(subprocess·CLI 답은 mock, 실행파일은 임시 폴더의 빈 파일)."""
import ast
import calendar
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import provider_worker  # noqa: E402
from hardening import finite  # noqa: E402
from providers import higgsfield  # noqa: E402
from providers.net import RateLimited  # noqa: E402

NOW = datetime(2026, 12, 8, 12, tzinfo=timezone.utc).timestamp()


def iso(days_ago):
    return datetime.fromtimestamp(NOW - days_ago * 86400, timezone.utc).isoformat().replace("+00:00", "Z")


def tx(days_ago, credits, action="spend", name="Seedance 2.5"):
    return {"action": action, "created_at": iso(days_ago), "credits": credits, "display_name": name}


def widget_parts(*names):
    tree = ast.parse((ROOT / "widget.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body if getattr(n, "name", "") in names
            or isinstance(n, ast.Assign) and any(getattr(t, "id", "") in names for t in n.targets)]
    ns = dict(datetime=datetime, calendar=calendar, time=time, re=re, finite=finite, threading=threading)
    exec(compile(ast.Module(body=keep, type_ignores=[]), "widget.py", "exec"), ns)
    return ns


class SummaryTest(unittest.TestCase):
    def test_counts_usage_since_subscription_grant_and_last_week(self):
        items = [tx(1, -38), tx(2, 38, "refund"), tx(3, -10.5), tx(9, -38),
                 tx(10, 3000, "grant", "Subscription Credits"), tx(11, -5), tx(12, 10, "grant", "Registration Credits")]
        granted_at, grant, used, week = higgsfield.summarize(items, NOW)
        self.assertAlmostEqual(granted_at, NOW - 10 * 86400, places=3)
        self.assertEqual(grant, 3000)
        self.assertEqual(used, 48.5)     # 38 − 38(환불) + 10.5 + 38
        self.assertEqual(week, 10.5)     # 7일 안: 38 − 38 + 10.5

    def test_ignores_other_grants_and_bad_rows(self):
        items = [tx(1, -2), tx(2, 10, "grant", "Registration Credits"), {"credits": "x"}, "junk",
                 {"action": "spend", "created_at": "어제", "credits": -9}, tx(3, float("nan"))]
        granted_at, grant, used, week = higgsfield.summarize(items, NOW)
        self.assertIsNone(granted_at)
        self.assertIsNone(grant)
        self.assertEqual((used, week), (2, 2))


class FetchTest(unittest.TestCase):
    def fake(self, pages, status=None):
        if status is None:
            status = {"credits": 2412.5, "email": "me@example.com", "subscription_plan_type": "ultra"}
        calls = []

        def run(args):
            calls.append(args)
            if args[:2] == ["account", "status"]:
                return status
            return pages[len(calls) - 2]
        return run, calls

    def test_returns_only_numbers_and_plan(self):
        run, calls = self.fake([{"items": [tx(1, -38), tx(10, 3000, "grant", "Subscription Credits")], "cursor": None}])
        with mock.patch.object(higgsfield, "run", run):
            out = higgsfield.fetch(NOW)
        self.assertEqual(out["credits"], 2412.5)
        self.assertEqual(out["plan"], "ultra")
        self.assertEqual((out["grant"], out["used"], out["week"]), (3000, 38, 38))
        self.assertNotIn("me@example.com", json.dumps(out))
        self.assertNotIn("Seedance", json.dumps(out))
        self.assertEqual(calls[1], ["account", "transactions", "--size", "100"])

    def test_pages_until_grant_and_a_week_are_covered(self):
        pages = [{"items": [tx(1, -1)], "cursor": "c1"},
                 {"items": [tx(5, -2)], "cursor": "c2"},
                 {"items": [tx(20, 3000, "grant", "Subscription Credits"), tx(21, -4)], "cursor": "c3"}]
        run, calls = self.fake(pages)
        with mock.patch.object(higgsfield, "run", run):
            out = higgsfield.fetch(NOW)
        self.assertEqual(len(calls), 4)  # 잔액 + 3쪽, 4쪽째는 묻지 않는다
        self.assertEqual(calls[2][-1], "--cursor=c1")
        self.assertEqual((out["used"], out["week"]), (3, 3))

    def test_odd_cursor_ends_paging(self):
        for cursor in ("--help", "-x", "a b", "x" * 600, 5):
            run, calls = self.fake([{"items": [tx(1, -1)], "cursor": cursor}])
            with mock.patch.object(higgsfield, "run", run):
                higgsfield.fetch(NOW)
            self.assertEqual(len(calls), 2, cursor)

    def test_stops_paging_near_the_deadline(self):
        pages = [{"items": [tx(0.1, -1)], "cursor": f"c{i}"} for i in range(higgsfield.MAX_PAGES)]
        run, calls = self.fake(pages)
        clock = iter([0, 0, 100, 100, 100])
        with mock.patch.object(higgsfield, "run", run), mock.patch.object(higgsfield.time, "monotonic", lambda: next(clock)):
            out = higgsfield.fetch(NOW)
        self.assertEqual(len(calls), 3)  # 잔액 + 1쪽 + (마감 전) 2쪽
        self.assertIsNone(out["used"])

    def test_unknown_when_grant_or_week_is_out_of_reach(self):
        pages = [{"items": [tx(0.1, -1)], "cursor": f"c{i}"} for i in range(higgsfield.MAX_PAGES)]
        run, calls = self.fake(pages)
        with mock.patch.object(higgsfield, "run", run):
            out = higgsfield.fetch(NOW)
        self.assertEqual(len(calls), 1 + higgsfield.MAX_PAGES)
        self.assertIsNone(out["used"])
        self.assertIsNone(out["week"])
        self.assertIsNone(out["granted_at"])

    def test_rejects_odd_balance_and_plan(self):
        for status in ({"credits": "many"}, {"credits": float("inf")}, {}, []):
            run, _ = self.fake([{"items": [], "cursor": None}], status)
            with mock.patch.object(higgsfield, "run", run), self.assertRaises(RuntimeError):
                higgsfield.fetch(NOW)
        run, _ = self.fake([{"items": [], "cursor": None}], {"credits": 5, "subscription_plan_type": "<b>x</b>"})
        with mock.patch.object(higgsfield, "run", run):
            self.assertEqual(higgsfield.fetch(NOW)["plan"], "")


class RunTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.exe = Path(self.temp.name) / "higgsfield" / higgsfield.BIN
        self.exe.parent.mkdir()
        self.exe.write_bytes(b"")

    def call(self, returncode=0, stdout=b"{}", stderr=b""):
        done = subprocess.CompletedProcess([], returncode, stdout, stderr)
        with mock.patch.object(higgsfield, "find_cli", return_value=self.exe), \
                mock.patch.object(higgsfield.subprocess, "run", return_value=done) as run:
            try:
                return higgsfield.run(["account", "status"]), run
            except Exception as ex:
                return ex, run

    def test_runs_cli_directly_with_update_check_and_telemetry_off(self):
        out, run = self.call(stdout=b'{"credits": 1}')
        self.assertEqual(out, {"credits": 1})
        args, kw = run.call_args
        self.assertEqual(args[0], [str(self.exe), "account", "status", "--json", "--no-color"])
        self.assertNotIn("shell", kw)
        self.assertEqual(kw["env"]["HIGGSFIELD_NO_UPDATE_CHECK"], "1")
        self.assertEqual(kw["env"]["HIGGSFIELD_DISABLE_TELEMETRY"], "1")
        self.assertEqual(kw["stdin"], subprocess.DEVNULL)

    def test_errors_become_fixed_messages(self):
        cases = [(b"Error: higgsfield: request failed (no response received)\nHint: Run: hf auth login", higgsfield.NO_REPLY),
                 (b"Error: unauthorized\nHint: Run: hf auth login", higgsfield.NO_LOGIN),
                 (b"Error: workspace_membership_required token=abc", higgsfield.WORKSPACE),
                 (b"Error: something secret-ish C:\\Users\\me", higgsfield.FAILED)]
        for stderr, message in cases:
            ex, _ = self.call(returncode=2, stderr=stderr)
            self.assertEqual(str(ex), message)
        ex, _ = self.call(returncode=1, stderr=b"higgsfield: rate limited")
        self.assertIsInstance(ex, RateLimited)
        ex, _ = self.call(stdout=b"not json")
        self.assertEqual(str(ex), higgsfield.FAILED)

    def test_missing_cli_and_timeout(self):
        with mock.patch.object(higgsfield, "find_cli", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "찾지 못했어요"):
                higgsfield.run(["account", "status"])
        with mock.patch.object(higgsfield, "find_cli", return_value=self.exe), \
                mock.patch.object(higgsfield.subprocess, "run", side_effect=subprocess.TimeoutExpired("hf", 30)):
            with self.assertRaisesRegex(RuntimeError, "시간 초과"):
                higgsfield.run(["account", "status"])

    def test_find_cli_only_takes_higgsfield_binaries(self):
        other = Path(self.temp.name) / "huggingface" / higgsfield.BIN
        other.parent.mkdir()
        other.write_bytes(b"")
        script = Path(self.temp.name) / "higgsfield" / "higgsfield.js"
        script.write_bytes(b"")
        with mock.patch.object(higgsfield, "candidates", return_value=[other, script, Path(self.temp.name) / "none", self.exe]):
            self.assertEqual(higgsfield.find_cli(), self.exe.resolve())
        with mock.patch.object(higgsfield, "candidates", return_value=[other, script]):
            self.assertIsNone(higgsfield.find_cli())

    def test_path_search_skips_current_and_relative_folders(self):
        here = Path(self.temp.name) / "here"
        here.mkdir()
        name = "higgsfield" + (".exe" if sys.platform == "win32" else "")
        (here / name).write_bytes(b"")
        old = Path.cwd()
        higgsfield.os.chdir(here)
        try:
            with mock.patch.dict(higgsfield.os.environ, {"PATH": higgsfield.os.pathsep.join([".", "here", ""])}):
                self.assertIsNone(higgsfield.on_path("higgsfield"))
        finally:
            higgsfield.os.chdir(old)
        with mock.patch.dict(higgsfield.os.environ, {"PATH": str(here)}):
            self.assertEqual(higgsfield.on_path("higgsfield"), here / name)

    @unittest.skipUnless(sys.platform == "win32", "윈도우 npm 배치")
    def test_npm_shim_leads_to_vendor_binary(self):
        npm = Path(self.temp.name) / "npm"
        vendor = npm / "node_modules" / "@higgsfield" / "cli" / "vendor"
        vendor.mkdir(parents=True)
        (vendor / "hf.exe").write_bytes(b"")
        (npm / "higgsfield.cmd").write_bytes(b"")
        with mock.patch.dict(higgsfield.os.environ, {"APPDATA": self.temp.name, "PATH": str(npm)}):
            self.assertEqual(higgsfield.find_cli(), (vendor / "hf.exe").resolve())


class BrokerTest(unittest.TestCase):
    def test_hf_question_is_checked(self):
        with mock.patch.object(higgsfield, "fetch", return_value={"credits": 1.0}) as fetch:
            self.assertEqual(provider_worker.answer({"op": "hf", "provider": "higgsfield", "path": None}), {"ok": {"credits": 1.0}})
            for bad in ({"op": "hf", "provider": "claude", "path": None},
                        {"op": "hf", "provider": "higgsfield", "path": "C:/x/credentials.json"},
                        {"op": "hf", "provider": "higgsfield", "value": 1},
                        {"op": "fetch", "provider": "higgsfield", "path": None},
                        {"op": "inspect", "provider": "higgsfield", "path": None},
                        {"op": "credit", "provider": "higgsfield", "value": 1}):
                self.assertIn("error", provider_worker.answer(bad), bad)
            self.assertEqual(fetch.call_count, 1)

    def test_widget_client_only_sends_hf_for_higgsfield(self):
        ns = widget_parts("ProviderBroker")
        ns["provider_meta"] = SimpleNamespace(BY_KEY={"claude": 1, "gpt": 1, "gemini": 1})
        broker = ns["ProviderBroker"].__new__(ns["ProviderBroker"])
        for op, key in (("fetch", "higgsfield"), ("hf", "claude"), ("inspect", "higgsfield")):
            with self.assertRaises(ValueError):
                broker.call(op, key)


class WidgetTest(unittest.TestCase):
    def test_hf_value_keeps_only_known_fields(self):
        clean = widget_parts("hf_value")["hf_value"]
        out = clean({"credits": 12.5, "plan": "ultra", "observed_at": NOW, "granted_at": NOW - 86400, "grant": 3000,
                     "used": 38, "week": "x", "email": "me@example.com"})
        self.assertEqual(out, {"credits": 12.5, "plan": "ultra", "observed_at": NOW, "granted_at": NOW - 86400,
                               "grant": 3000.0, "used": 38.0, "week": None})
        self.assertIsNone(clean({"credits": "1", "observed_at": NOW}))
        self.assertIsNone(clean(None))
        self.assertEqual(clean({"credits": 1, "observed_at": NOW, "plan": "Pro<script>"})["plan"], "")

    def test_next_grant_is_same_day_next_month(self):
        add_month = widget_parts("add_month")["add_month"]
        at = lambda *a: datetime(*a).timestamp()
        self.assertEqual(add_month(at(2026, 12, 1, 9), at(2026, 12, 8)), at(2027, 1, 1, 9))
        self.assertEqual(add_month(at(2026, 1, 31, 9), at(2026, 2, 3)), at(2026, 2, 28, 9))
        self.assertEqual(add_month(at(2026, 10, 1, 9), at(2026, 12, 8)), at(2027, 1, 1, 9))  # 지급을 못 봤어도 앞날

    def make_api(self, enabled=False, limited=False):
        ns = widget_parts("Api")
        app = mock.Mock()
        app.lock, app.cfg = threading.Lock(), {"hf_enabled": enabled}
        app.next_at, app.limited = {"higgsfield": 9e9}, {"higgsfield": 2} if limited else {}
        app.hf = {"value": {"credits": 1}, "err": "x", "tried": 0}
        ns["save_config"] = mock.Mock()
        api = ns["Api"].__new__(ns["Api"])
        api._app = app
        return api, app

    def test_turning_on_fetches_now_unless_rate_limited(self):
        api, app = self.make_api()
        api.set_hf_enabled(True)
        self.assertTrue(app.cfg["hf_enabled"])
        self.assertEqual(app.next_at, {})
        api, app = self.make_api(limited=True)
        api.set_hf_enabled(True)
        self.assertEqual(app.next_at, {"higgsfield": 9e9})

    def test_turning_on_again_does_not_refetch(self):
        api, app = self.make_api(enabled=True)
        api.set_hf_enabled(True)
        self.assertEqual(app.next_at, {"higgsfield": 9e9})

    def test_forced_polls_are_spaced(self):
        ns = widget_parts("Core", "HF_POLL", "HF_MIN")
        core = ns["Core"].__new__(ns["Core"])
        core.lock, core.cfg = threading.Lock(), {"hf_enabled": True}
        core.next_at, core.limited, core.hf = {"higgsfield": time.time() + 999}, {}, {"value": None, "err": "", "tried": 0}
        call = ns["provider_call"] = mock.Mock(return_value=None)
        ns["hf_value"] = lambda raw: None
        ns["next_poll"] = lambda *a: (time.time() + 1800, 0)
        ns["RateLimited"], ns["hm"] = RateLimited, str
        core._fetch_hf(force=True)
        core.next_at["higgsfield"] = time.time() + 999
        core._fetch_hf(force=True)   # 5분 안의 두 번째 새로고침은 CLI 를 실행하지 않는다
        self.assertEqual(call.call_count, 1)

    def test_turning_off_forgets_values_and_rejects_non_bool(self):
        api, app = self.make_api(enabled=True)
        api.set_hf_enabled(False)
        self.assertEqual((app.hf["value"], app.hf["err"]), (None, ""))
        self.assertIn("error", api.set_hf_enabled("yes"))
        self.assertFalse(app.cfg["hf_enabled"])


if __name__ == "__main__":
    unittest.main()
