import ast
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def parts(*names):
    tree = ast.parse((ROOT / "widget.py").read_text(encoding="utf-8"))
    keep = [n for n in tree.body if getattr(n, "name", "") in names
            or isinstance(n, ast.Assign) and any(getattr(t, "id", "") in names for t in n.targets)]
    ns = {"re": re, "Path": Path, "subprocess": subprocess, "unicodedata": __import__("unicodedata")}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "widget.py", "exec"), ns)
    return ns


class UpdateCheckTest(unittest.TestCase):
    """새 버전 알림: GitHub 최신 릴리스의 태그 번호만 보고, 지금보다 클 때만 알린다."""

    def setUp(self):
        self.ns = parts("VERSION", "parse_version", "newer_version")

    def test_parse_version(self):
        p = self.ns["parse_version"]
        self.assertEqual(p("v1.2.3"), (1, 2, 3))
        self.assertEqual(p("0.10.0"), (0, 10, 0))
        for bad in ("v1.2", "1.2.3-beta", "<b>1.2.3</b>", None, 123, "v99999.0.0"):
            self.assertIsNone(p(bad))

    def test_only_newer_release_is_reported(self):
        newer = self.ns["newer_version"]
        self.assertEqual(newer({"tag_name": "v0.2.1"}, "0.2.0"), "0.2.1")
        self.assertEqual(newer({"tag_name": "v0.10.0"}, "0.9.9"), "0.10.0")  # 글자가 아니라 숫자로 비교한다
        self.assertIsNone(newer({"tag_name": "v0.2.0"}, "0.2.0"))
        self.assertIsNone(newer({"tag_name": "v0.1.9"}, "0.2.0"))
        self.assertIsNone(newer({"tag_name": "nightly"}, "0.2.0"))
        self.assertIsNone(newer(["v9.9.9"], "0.2.0"))
        self.assertIsNone(newer({"tag_name": "v1.0.0"}, "dev"))

    def test_version_matches_tag_format(self):
        self.assertIsNotNone(self.ns["parse_version"](self.ns["VERSION"]))

    def test_release_page_is_fixed(self):
        src = (ROOT / "widget.py").read_text(encoding="utf-8")
        self.assertIn('RELEASES_URL = "https://github.com/daowle/Quota-Tank/releases/latest"', src)
        self.assertIn("webbrowser.open(RELEASES_URL)", src)


class ReleaseNotesTest(unittest.TestCase):
    """새 버전 상자에 보일 변경 내역: 글자만 남기고, 길면 자른다."""

    def setUp(self):
        self.notes = parts("release_notes")["release_notes"]

    def test_markdown_becomes_plain_text(self):
        body = "## 바뀐 점\r\n- **Higgsfield** 카드 [자세히](https://example.com)\r\n* 빈칸 수정 https://a.b/c\n\n\n\x07끝 `x` <b>굵게</b>"
        self.assertEqual(self.notes({"body": body}), "바뀐 점\n• Higgsfield 카드 자세히\n• 빈칸 수정\n\n끝 x <b>굵게</b>")

    def test_missing_odd_or_long_bodies(self):
        for reply in ({}, {"body": None}, {"body": 5}, ["x"], None):
            self.assertEqual(self.notes(reply), "")
        long = self.notes({"body": "\n".join(f"- 줄 {i}" for i in range(100))})
        self.assertEqual(long.count("\n"), 29)
        self.assertTrue(long.endswith("…"))
        self.assertLessEqual(len(self.notes({"body": "가" * 5000})), 1501)

    def test_invisible_format_characters_are_dropped(self):
        body = "안전\u202e함\u200b끝\u2066x\u2069"
        self.assertEqual(self.notes({"body": body}), "안전함끝x")


class UpdateCommandTest(unittest.TestCase):
    """소스로 실행하면 git 명령을, 실행파일이면 받는 곳을 쓴다."""

    def setUp(self):
        self.ns = parts("update_command", "copy_text")

    def test_source_checkout_gets_git_pull(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(self.ns["update_command"](d, False))           # git 폴더가 아니면(압축 파일로 받음) 받는 곳
            (Path(d) / ".git").mkdir()
            self.assertEqual(self.ns["update_command"](d, False), f'git -C "{d}" pull --ff-only')
            self.assertIsNone(self.ns["update_command"](d, True))            # 실행파일
        self.assertIsNone(self.ns["update_command"]('C:/a"b', False))
        with tempfile.TemporaryDirectory() as base:
            for name in ("$(calc)", "a`b", "%TEMP%", "a;b", "a!b", "a&b"):  # 실제로 있는 git 폴더여도 쓰지 않는다
                folder = Path(base) / name
                (folder / ".git").mkdir(parents=True)
                self.assertIsNone(self.ns["update_command"](str(folder), False), name)
        with tempfile.TemporaryDirectory(prefix="내 위젯 (1)") as d:
            (Path(d) / ".git").mkdir()
            self.assertEqual(self.ns["update_command"](d, False), f'git -C "{d}" pull --ff-only')

    def test_copy_text_uses_clipboard_tool_without_shell(self):
        ns = self.ns
        ns["MAC"], ns["codecs"] = False, __import__("codecs")
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run,                 mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):  # 맥에서도 윈도우 경로를 시험한다
            self.assertTrue(ns["copy_text"]("git pull"))
        args, kw = run.call_args
        self.assertEqual(args[0], ["clip"])
        self.assertEqual(kw["input"], b"\xff\xfe" + "git pull".encode("utf-16-le"))
        with mock.patch.object(subprocess, "run", side_effect=OSError):
            self.assertFalse(ns["copy_text"]("x"))


if __name__ == "__main__":
    unittest.main()
