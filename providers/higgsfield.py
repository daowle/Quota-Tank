"""Higgsfield 크레딧: 사용자가 설치하고 로그인한 공식 Higgsfield CLI 를 실행해 잔액과 최근 크레딧 내역을 받는다.

위젯은 Higgsfield 로그인 파일(~/.config/higgsfield/credentials.json)을 열지 않는다. 토큰을 읽고 갱신하는 일은 CLI 가 한다
(웹에서만 생성해도 CLI 가 실행될 때 스스로 토큰을 갱신하므로 카드가 멈추지 않는다).
이 모듈은 자격 증명 브로커에서만 불러온다. CLI 의 답에서 크레딧 숫자·플랜·지급 시각만 꺼내 돌려주고,
이메일·작업 이름·오류 원문은 화면으로 넘기지 않는다(SECURITY.md)."""
import json
import math
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from .meta import HOME
from .net import RateLimited

WIN = sys.platform == "win32"
BIN = "hf.exe" if WIN else "hf"
PLAN_RE = re.compile(r"[a-z][a-z0-9_]{0,23}")
CURSOR_RE = re.compile(r"[A-Za-z0-9_.:=+/][A-Za-z0-9_.:=+/-]{0,511}")  # 내역 다음 쪽 표시: '-' 로 시작하면 옵션처럼 읽힐 수 있어 받지 않는다
MAX_PAGES = 4        # 내역 100개씩 4쪽까지: 이번 지급 이후 사용량을 세는 데 보통 충분하다. 못 찾으면 사용량은 모른다고 둔다
MAX_OUTPUT = 1 << 20
TIMEOUT = 30         # CLI 한 번
BUDGET = 80          # 요청 하나(잔액 + 내역 여러 쪽)의 마감. 위젯은 90초까지 기다린다 — 그 뒤에 CLI 가 남아 돌지 않게 다음 쪽을 건너뛴다
WEEK = 7 * 86400
NO_CLI = "Higgsfield CLI 를 찾지 못했어요 · npm i -g @higgsfield/cli 로 설치하세요"
NO_LOGIN = "Higgsfield 로그인이 필요해요 · 터미널에서 higgsfield auth login"
NO_REPLY = "Higgsfield 에 연결하지 못했어요 · 네트워크나 로그인(higgsfield auth login)을 확인하세요"
WORKSPACE = "Higgsfield 워크스페이스를 고르세요 · 터미널에서 higgsfield workspace set"
FAILED = "Higgsfield 크레딧 조회 실패"


def on_path(name):
    """PATH 의 절대 경로 폴더에서만 찾는다. shutil.which 는 윈도우에서 현재 폴더를 먼저 보는데,
    위젯을 내려받기 폴더에서 켜면 그 폴더에 받아 둔 같은 이름의 파일을 30분마다 실행하게 된다."""
    for folder in (os.environ.get("PATH") or "").split(os.pathsep):
        if not folder or not Path(folder).is_absolute():
            continue
        for ext in ((".cmd", ".exe") if WIN else ("",)):
            path = Path(folder) / (name + ext)
            if path.is_file():
                return path
    return None


def candidates():
    """CLI 실행파일 후보. npm 은 higgsfield(.cmd) 가 node 로 vendor/hf(.exe) 를 띄우므로 그 실행파일을 직접 찾는다
    (윈도우에서 .cmd 를 부르려면 cmd.exe 를 거쳐야 한다). 홈브루 등은 higgsfield 가 바로 실행파일이다.
    맥에서 Finder 로 켠 위젯은 PATH 가 짧아 흔한 설치 위치도 함께 본다."""
    out = []
    path = on_path("higgsfield")
    if path:
        out.append(path.parent / "node_modules" / "@higgsfield" / "cli" / "vendor" / BIN)   # 윈도우 npm(higgsfield.cmd 옆)
        try:
            real = path.resolve()
            out += [real.parent.parent / "vendor" / BIN, real]  # 맥 npm: 링크가 가리키는 .../@higgsfield/cli/bin/higgsfield.js
        except (OSError, RuntimeError):
            pass
    if WIN:
        out.append(Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming") / "npm" / "node_modules" / "@higgsfield" / "cli" / "vendor" / BIN)
    else:
        for prefix in ("/opt/homebrew", "/usr/local"):
            out += [Path(prefix) / "lib" / "node_modules" / "@higgsfield" / "cli" / "vendor" / BIN, Path(prefix) / "bin" / "higgsfield"]
        out.append(HOME / ".local" / "bin" / "higgsfield")
    return out


def find_cli():
    """실제로 있는 첫 후보. 실제 경로에 'higgsfield' 가 들어 있어야 한다 — 같은 이름(hf)의 다른 CLI(Hugging Face 등)를 부르지 않게.
    윈도우는 .exe 만, 맥은 node 스크립트(.js)가 아닌 파일만 받는다(.js 는 옆 vendor 의 실행파일을 쓴다)."""
    for path in candidates():
        try:
            real = path.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        ok = real.suffix.lower() == ".exe" if WIN else real.suffix.lower() != ".js"
        if ok and real.is_file() and "higgsfield" in str(real).lower():
            return real
    return None


def run(args):
    """CLI 를 --json 으로 한 번 실행해 JSON 을 돌려준다. 실패 문구는 위젯이 정한 안내로 바꾼다(CLI 오류 원문을 넘기지 않는다)."""
    exe = find_cli()
    if exe is None:
        raise RuntimeError(NO_CLI)
    # 새 버전 확인·사용 통계 전송을 끈다: 위젯이 조회할 때마다 다른 곳으로 요청이 나가지 않게
    env = {**os.environ, "HIGGSFIELD_NO_UPDATE_CHECK": "1", "HIGGSFIELD_DISABLE_TELEMETRY": "1", "NO_COLOR": "1"}
    try:
        out = subprocess.run([str(exe), *args, "--json", "--no-color"], stdin=subprocess.DEVNULL, capture_output=True,
                             timeout=TIMEOUT, env=env, creationflags=subprocess.CREATE_NO_WINDOW if WIN else 0)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Higgsfield 조회 시간 초과 · 네트워크를 확인하세요") from None
    except OSError:
        raise RuntimeError("Higgsfield CLI 를 실행하지 못했어요") from None
    if out.returncode != 0:
        raise failure(out.stderr[:8192].decode("utf-8", "replace") + out.stdout[:8192].decode("utf-8", "replace"))
    if len(out.stdout) > MAX_OUTPUT:
        raise RuntimeError(FAILED)
    try:
        return json.loads(out.stdout.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise RuntimeError(FAILED) from None


def failure(text):
    """CLI 오류 출력 → 화면에 보낼 예외. 판단에만 쓰고 원문은 버린다."""
    low = text.lower()
    if "rate limit" in low or "429" in low:
        return RateLimited(None)
    if "workspace" in low:
        return RuntimeError(WORKSPACE)
    if "no response" in low:  # 로그인 정보가 없을 때도 이렇게 답한다(CLI 1.1.25)
        return RuntimeError(NO_REPLY)
    if "auth login" in low or "unauthorized" in low or "401" in low or "not logged" in low:
        return RuntimeError(NO_LOGIN)
    return RuntimeError(FAILED)


def number(value, low=-1e9, high=1e9):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def when(text):
    """내역의 created_at("2026-12-07T01:51:29.586207Z") → epoch. 모양이 다르면 None."""
    if not isinstance(text, str) or len(text) > 40:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def summarize(items, now):
    """내역(최근 것부터) → (지난 구독 지급 시각|None, 지급량|None, 그 뒤 순사용량, 최근 7일 순사용량).
    순사용량 = 사용(spend, 음수) − 환불(refund, 양수). 가입 크레딧 같은 다른 지급은 주기로 보지 않는다."""
    granted_at = grant = None
    used = week = 0.0
    for item in items:
        if not isinstance(item, dict):
            continue
        t, credits, action = when(item.get("created_at")), item.get("credits"), item.get("action")
        if t is None or not number(credits):
            continue
        name = str(item.get("display_name") or "").lower()
        if action == "grant" and credits > 0 and "subscription" in name and granted_at is None:
            granted_at, grant = t, float(credits)
            continue
        if action not in ("spend", "refund"):
            continue
        if granted_at is None:
            used -= credits
        if t >= now - WEEK:
            week -= credits
    return granted_at, grant, used, week


def fetch(now=None):
    """{"credits": 잔액, "plan": "ultra" 등, "granted_at": 지난 구독 지급 epoch|None, "grant": 지급량|None,
        "used": 지급 뒤 순사용량|None, "week": 최근 7일 순사용량|None, "observed_at"}"""
    now = time.time() if now is None else now
    status = run(["account", "status"])
    credits = status.get("credits") if isinstance(status, dict) else None
    if not number(credits, -1e6, 1e9):
        raise RuntimeError(FAILED)
    plan = status.get("subscription_plan_type")
    plan = plan.lower() if isinstance(plan, str) and PLAN_RE.fullmatch(plan.lower()) else ""
    items, cursor, done, start = [], None, False, time.monotonic()
    for _ in range(MAX_PAGES):
        if cursor and time.monotonic() - start > BUDGET - TIMEOUT:
            break  # 한 쪽 더 받으면 마감을 넘길 수 있다: 받은 데까지만 센다
        page = run(["account", "transactions", "--size", "100", *([f"--cursor={cursor}"] if cursor else [])])
        rows = page.get("items") if isinstance(page, dict) else None
        if not isinstance(rows, list):
            raise RuntimeError(FAILED)
        items += rows
        cursor = page.get("cursor")
        granted_at, *_ = summarize(items, now)
        oldest = min((t for t in (when(r.get("created_at")) for r in rows if isinstance(r, dict)) if t), default=None)
        if not (isinstance(cursor, str) and CURSOR_RE.fullmatch(cursor)):
            done = True  # 내역 끝까지 봤다
            break
        if granted_at is not None and oldest is not None and oldest < now - WEEK:
            break
    granted_at, grant, used, week = summarize(items, now)
    oldest = min((t for t in (when(r.get("created_at")) for r in items if isinstance(r, dict)) if t), default=now)
    return {"credits": round(float(credits), 2), "plan": plan, "granted_at": granted_at, "grant": grant,
            "used": round(used, 2) if granted_at is not None else None,
            # 7일 전까지 내역을 다 봤을 때만(내역이 짧아 끝까지 봤거나 더 오래된 것까지 받았을 때)
            "week": round(week, 2) if done or oldest < now - WEEK else None,
            "observed_at": now}
