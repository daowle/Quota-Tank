"""오늘 쓸 몫의 출발점(day_start_usage)과 인사이트 패턴 계산. 실제 계정·설정 폴더를 쓰지 않는다."""
import ast
import statistics
import sys
import unittest
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SOURCE = ast.parse((ROOT / "widget.py").read_text(encoding="utf-8"))


def load(names, **ns):
    body = [n for n in SOURCE.body if getattr(n, "name", "") in names
            or isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in names]
    exec(compile(ast.Module(body=body, type_ignores=[]), "widget.py", "exec"), ns)
    return ns


class DayStartUsageTest(unittest.TestCase):
    # 오늘 쓸 몫의 출발점: 하루 기준 시각의 주간 사용률
    f = staticmethod(load({"day_start_usage", "WEEK"})["day_start_usage"])

    def test_takes_the_last_reading_before_the_day_start(self):
        rw, start = 2_000_000_000, 2_000_000_000 - 3 * 86400
        rows = [dict(t=start - 7200, uw=40, rw=rw), dict(t=start - 60, uw=44, rw=rw + 60), dict(t=start + 600, uw=50, rw=rw)]
        self.assertEqual(self.f(rows, rw + 30, start), 44)  # resets_at 이 1분 안팎 흔들려도 같은 주

    def test_falls_back_to_the_first_reading_today(self):
        rw, start = 2_000_000_000, 2_000_000_000 - 3 * 86400
        rows = [dict(t=start - 600, uw=90, rw=rw - WEEK_S), dict(t=start + 600, uw=50, rw=rw), dict(t=start + 900, uw=52, rw=rw)]
        self.assertEqual(self.f(rows, rw, start), 50)  # 지난주 기록은 쓰지 않는다

    def test_new_week_today_starts_from_zero_and_unknown_is_none(self):
        start = 2_000_000_000
        self.assertEqual(self.f([], start + WEEK_S + 3600, start), 0.0)
        self.assertIsNone(self.f([dict(t=start, uw=5, rw=start + 86400)], start + 3 * 86400, start))
        self.assertIsNone(self.f([dict(t=start, uw=5, rw=None)], None, start))


class InsightsDataTest(unittest.TestCase):
    # 인사이트 창은 패턴 한 쪽만 그린다: 사이클 수·한도 도달·첫 시작·히트맵·겹침만 돌려준다
    def test_pattern_values_only(self):
        now = 2_000_000_000
        rows = {"claude": [dict(t=now - 3600, u5=100, r5=now + 3600, uw=10, rw=None)],
                "gpt": [dict(t=now - 3600, u5=40, r5=now + 7200, uw=10, rw=None)]}
        hist = SimpleNamespace(rows=rows["claude"] + rows["gpt"], svc_rows=lambda k: rows.get(k, []))
        ns = load({"insights_data", "windows"}, INSIGHT_DAYS=30, FIVE_H=18000, claude_past=lambda: [],
                  SERVICES=[("claude", "Claude", None), ("gpt", "Codex", None)],
                  defaultdict=defaultdict, datetime=datetime, statistics=statistics)
        out = ns["insights_data"](hist, now)
        self.assertEqual(set(out), {"samples", "days", "span_days", "estimated", "svc", "overlap_pct"})
        self.assertEqual(set(out["svc"]["claude"]), {"n", "hits", "first", "heat"})
        self.assertEqual((out["svc"]["claude"]["n"], out["svc"]["claude"]["hits"]), (1, 1))
        self.assertEqual((out["svc"]["gpt"]["n"], out["svc"]["gpt"]["hits"]), (1, 0))
        self.assertAlmostEqual(out["overlap_pct"], 4 / 6 * 100)  # 5시간 창 둘이 1시간 어긋나 겹친다


WEEK_S = 7 * 86400


if __name__ == "__main__":
    unittest.main()
