# 배포 보안과 검증 범위

## 보호 대상

위젯 사용자의 로그인 토큰, 개인 기록, 터미널과 작성자의 배포 파일을 보호한다.
다른 웹사이트, 변조된 표시 문자열, 잘못된 로컬 기록, 의존성 변경, 잘못 포장된 리소스를 주요 입력 경계로 취급한다.

## 적용한 방어

- Windows WebView2 메시지는 문서 주소, 허용 함수 이름, 인자 배열, 콜백 ID, 메시지 크기를 검증한 뒤 처리한다. Python 앱 객체 전체를 JS에 공개하지 않는다. 인사이트 창에는 읽기·창 조작에 필요한 함수만 공개한다.
- Windows 창은 지정한 로컬 문서에서 다른 주소로 이동하거나 새 창을 열 수 없다. 카메라·마이크 등의 권한 요청을 거부한다. 다운로드, 파일 URL 접근, 원격 디버깅, 개발자 도구와 SSL 오류 무시를 끈다.
- 로컬 HTTP 서버는 명시한 정적 파일만 반환한다. 자격증명이나 Python API를 HTTP로 제공하지 않는다. 잘못된 Host, 교차 사이트 요청과 쓰기 요청을 거부한다.
- CSP는 외부 요청, 프레임, 폼 전송, 임의 인라인 스크립트를 차단한다. 앱의 인라인 스크립트만 SHA-256 해시로 허용한다. 폰트·CSS·JS는 번들에서 제공한다. UI에 삽입하는 오류와 모델 이름은 HTML 이스케이프한다.
- OAuth 요청·API 크레딧 비용 보고서 조회·서비스 장애 상태 조회는 HTTPS만 사용하고 리디렉션을 거부한다. 응답과 자격증명 파일은 2 MiB로 제한한다. 토큰은 화면·위젯 설정·사용량 기록에 저장하지 않는다.
- 로그인 토큰은 자격 증명 브로커 프로세스(`provider_worker.py`)만 읽는다. 화면 프로세스는 서비스 정보(`providers.meta`)만 불러오고(테스트로 확인), 위젯이 만든 익명 파이프로 정해진 아홉 가지 질문(`fetch`·`inspect`·`profiles`·`default_email`·`active`·`switch`·`credit`·`credit_key`·`hf`)만 보낸다. 브로커는 요청 형식·크기와 로그인 파일 경로를 검사한다. 사용량 조회는 표준 이름(`.credentials.json`·`auth.json`, 바로 가기로 다른 파일을 가리키는 경우 제외)이거나 연결할 때 확인해 설정에 등록한 경로만 받고, 연결 전 확인은 JSON 파일만 받는다. 60초에 240개·동시 16개로 요청을 제한한다. 사용량 숫자·이메일·유효 여부만 돌려주고 OS·네트워크 오류 원문은 보내지 않는다. 규칙을 어긴 연결은 끊고 위젯이 브로커를 새로 띄운다. 위젯이 끝나면 브로커도 끝난다.
- 작업 계정 바꾸기(윈도우만)는 위젯이 로그인 파일에 쓰는 유일한 기능이다. 브로커가 기본 로그인 자리(`~/.claude/.credentials.json`·`~/.claude.json`의 `oauthAccount`, `~/.codex/auth.json`)와 설정에 연결된 추가 계정 폴더(홈 바로 아래 `.claude*`·`.codex*` 폴더의 표준 이름 로그인 파일만. 파일에서 선택으로 연결한 다른 위치는 원래 기본 계정의 로그인을 맡기지 않는다) 사이에서 계정 칸만 맞바꾼다. 상태 확인(`active`)과 전환은 브로커 안에서 같은 잠금으로 한 번에 하나씩 돈다. Claude 는 `claudeAiOauth`·`trustedDeviceToken` 만 옮기고 MCP 로그인처럼 PC 에 묶인 칸은 제자리에 둔다. 토큰을 복사하지 않고 맞바꾸므로 같은 갱신 토큰이 두 곳에 남지 않으며, 토큰은 화면 프로세스·설정·기록으로 나가지 않는다(`switch`·`active` 의 답은 원래 기본 계정을 맡아 둔 로그인 파일 경로 또는 null 뿐이다). 쓰기 전에 Claude Code 가 토큰 갱신·설정 쓰기에 쓰는 잠금(`.oauth_refresh.lock`·`<폴더>.lock`·`.claude.json.lock`, npm proper-lockfile 방식)을 같이 잡고, Codex 는 실행 중이면 바꾸지 않는다. 새 내용을 같은 폴더의 임시 파일(`*.quotatank-next`)에 디스크까지 쓴 뒤 일지(`.quotatank-swap.json`, 경로만 담는다)를 남기고 이름 바꾸기로 끼우며, 중간에 끊기면 다음 확인 때 일지대로 마저 끝낸다. 일지에 적힌 파일이 그 폴더 짝의 로그인·설정 파일이 아니면 따르지 않는다. 원래 기본 계정을 맡은 폴더에는 표시 파일(`.quotatank-default`)을 두고, 그 계정은 삭제할 수 없게 한다. 메인 창 브리지에는 카드 키 하나만 받는 `switch_account` 를 더했다. 한계: Claude Code 가 바뀐 로그인 파일을 다시 읽는 동작과 잠금 규칙은 공식 문서가 아니라 공개된 서드파티 도구(claude-swap)의 분석에 기댄 것이라 Claude Code 업데이트로 바뀔 수 있고, 실제 계정으로는 검증하지 않았다. Claude Code 가 `~/.claude.json` 을 쓸 때마다 그 잠금을 잡는지도 확인하지 못해, 읽기와 바꿔 끼우기 사이에 Claude Code 가 쓴 다른 칸(프로젝트·카운터 등)이 덮어써질 수 있다. Codex 가 실행 중이 아님을 확인한 뒤 바꾸기 전에 새로 켜지는 틈도 막지 못한다. 위젯은 계정을 연달아 바꾸지 못하게 10초를 두고, 바꾼 뒤에도 429 로 기다리는 곳은 앞당겨 조회하지 않는다.
- API 크레딧(`providers/anthropic_api.py`, 브로커 전용)은 사용자가 넣은 Claude Console 관리자 키(`sk-ant-admin…`)로 조직의 비용 보고서(`GET https://api.anthropic.com/v1/organizations/cost_report`)만 읽는다. 키는 윈도우 자격 증명 관리자·맥 키체인(`QuotaTank:anthropic-admin-key`)에만 저장하고 설정 파일·기록에는 쓰지 않는다. 화면에서 브로커로는 `credit_key`(형식을 확인한 키 저장, 빈 문자열이면 지우기, 없으면 저장 여부)와 `credit`(최근 40일 안의 결제 주기 시작 시각)만 보낼 수 있고, 답은 저장 여부(불리언)·쓴 금액(달러)·날짜별 금액(UTC 날짜와 달러, 최대 62줄. 지금은 화면에 그리지 않는다)·확인 시각과 정해진 안내 문구뿐이다(요청 오류 원문은 헤더가 섞일 수 있어 넘기지 않는다). 키를 돌려받는 질문은 없다. 키는 입력 칸 → 브리지(`set_credit_key`) → 브로커로 한 번 지나가며 화면 프로세스는 저장하지 않는다. 조회는 30분마다(`next_poll`, 429 면 늦춘다). 결제일·키를 바꾸면 바로 다시 확인하지만 429 로 기다리는 동안에는 기다린다. 관리자 키는 조직 전체의 관리 권한이 있으므로, 위젯은 비용 보고서 외의 관리 기능을 부르지 않는다. 자격 증명 관리자·키체인 항목은 같은 사용자 권한의 다른 프로세스도 읽을 수 있다(로그인 파일과 같은 수준). 맥에서는 키를 저장할 때 `/usr/bin/security` 명령 인자로 넘겨 같은 사용자의 프로세스 목록에 잠깐 보일 수 있다(맥 실기 미확인).
- Higgsfield 크레딧(기본 꺼짐, `providers/higgsfield.py`, 브로커 전용)은 위젯이 Higgsfield 로그인 파일(`~/.config/higgsfield/credentials.json`)을 열지 않고, 사용자가 설치한 공식 Higgsfield CLI 를 브로커가 고정 인자(`account status --json`, `account transactions --size 100 [--cursor=…] --json`)로 실행해 답을 받는다. 셸·cmd.exe 를 거치지 않는다. 다음 쪽 표시(cursor)는 CLI 출력에서 오므로 허용 문자만, `-` 로 시작하지 않는 값만 `--cursor=값` 한 인자로 넘긴다. 실행파일은 PATH 의 절대 경로 폴더(현재 폴더는 보지 않는다)에서 찾은 `higgsfield` 가 가리키는 npm 패키지의 `vendor/hf(.exe)` 나 실행파일로 설치된 `higgsfield`, 흔한 설치 위치에서 찾는다(윈도우는 `.exe` 만). 실제 경로에 `higgsfield` 가 들어 있어야 한다는 조건은 같은 이름(`hf`)의 다른 CLI 를 부르지 않게 하는 장치일 뿐, 바꿔 끼운 파일을 막지는 못한다(그 파일을 바꿀 수 있는 같은 사용자 권한의 프로세스는 로그인 파일도 읽을 수 있다). **외부 요청 규칙(`providers.net.http_json`)의 예외**다: 요청은 CLI 가 직접 보내고, CLI 가 토큰을 갱신하면서 자기 로그인 파일에 쓸 수 있다. 실행할 때 `HIGGSFIELD_NO_UPDATE_CHECK`·`HIGGSFIELD_DISABLE_TELEMETRY` 를 넣지만, CLI 가 이 값을 따르는지는 실행파일 안의 이름으로만 봤고 동작으로 확인하지 않았다. 화면에서 브로커로는 인자 없는 `hf`(provider `higgsfield`)만 보낼 수 있고, 답은 잔액·플랜(영문 소문자)·지난 구독 지급 시각·지급량·지급 뒤 순사용량·최근 7일 순사용량·확인 시각뿐이다. 이메일·작업 이름·CLI 오류 원문은 넘기지 않고, 정해진 안내 문구로 바꾼다. 조회는 켜 두었을 때 30분마다 한다(`next_poll`, 429 면 늦춘다). 새로고침·리셋으로 앞당기는 조회도 5분에 한 번까지다. CLI 한 번은 30초로 제한한다. 요청 하나는 브로커 안에서 80초가 지나면 다음 쪽을 건너뛰지만, 이미 실행 중인 CLI 는 끝날 때까지 기다린다(최대 약 110초). 위젯은 90초까지 기다린다.
- 공유 사용량 나누기(`share.py`)는 화면 프로세스에서 이미 비용 집계가 읽는 Claude Code 기록(`~/.claude/projects`)과 위젯 자체 기록만 쓴다. 새 외부 요청·브로커 질문·토큰 접근이 없고 조회 간격도 바꾸지 않는다. 최근 6시간 안에 바뀐 기록 파일만 다시 읽으며, 읽는 것은 응답의 토큰 수·모델·시각뿐이다. 메인 창 브리지에는 불리언·요금제 문자열(`auto`·`pro`·`max5`·`max20`)·기간(`h5`·`week`)만 받는 네 함수(`toggle_shared_split`·`set_share_plan`·`calibrate_share`·`reset_share_calibration`)를 더했고, 환산 계수 파일(`share_state.json`)은 읽을 때 형식과 범위를 검사한다.
- 터미널 답변 알림(기본 켬)은 화면 프로세스가 Claude Code 의 실행 세션 파일(`~/.claude/sessions/<pid>.json`)에서 pid·세션 ID·폴더 이름·세션 이름·상태·상태 시각만 읽는다(64 KiB 넘는 파일은 건너뛴다). 옆의 `.key` 파일은 열지 않고, 새 외부 요청·브로커 질문이 없다. 줄마다 보이는 사용량 몫은 그 세션의 Claude Code 기록(`~/.claude/projects/*/<세션 ID>.jsonl` 과 `<세션 ID>/` 아래 하위 에이전트 기록, 세션 ID 는 영숫자·`-`·`_` 8~64자만 경로에 쓴다)을 비용 집계와 같은 함수(`_scan_claude_file`)로 1분마다 읽어(바뀐 파일만 다시) 응답의 토큰 수·모델·시각만 쓴다. 대화 내용은 화면으로 나가지 않는다. 메인 창 브리지에는 `focus_terminal`(세션 id 글 하나)을 더했다: 지금 목록에 있는 세션 id 만 받고, 그 pid 에서 부모 프로세스로 올라가며(탐색기·서비스 프로세스에서 멈춘다) 그 프로세스가 붙은 ConPTY 의사 콘솔 창(`PseudoConsoleWindow`)의 주인 창, 없으면 그 단계의 보이는 창(예전 콘솔은 conhost 창)을 앞으로 가져오기만 한다(SetForegroundWindow, 입력을 보내지 않는다). 누른 입력은 WebView2 자식 프로세스가 받아 위젯이 앞 창을 바꿀 권한이 없으므로, 그때 맨 앞 창의 입력 스레드에 잠깐 붙는다(AttachThreadInput). 목록은 최대 2초 전 것이라 그 사이 pid 가 재사용되거나, 끝난 부모의 pid 를 다른 프로세스가 쓰면 엉뚱한 창이 앞으로 올 수 있다(포커스만 바뀐다). 세션 속도(최근 30분)와 이번 작업이 쓴 몫도 같은 기록에서 센다. 메인 창 브리지의 `set_option`(이름·불리언)은 알림 설정 다섯 개(`reset_alert`·`term_alert`·`term_sound`·`status_check`·`update_check`)만 바꾼다. 세션 목록은 메인 창 `state` 응답에만 담는다. 화면에서는 이름을 `textContent` 로만 넣는다.
- 처음 실행 안내는 메인 창 브리지의 `welcome`(인자 없음: 브로커의 기존 `default_email`·`profiles` 답과 기본 로그인 파일이 있는지, 시작 시 실행 상태만 돌려준다)과 `finish_welcome`(건너뛰기면 `null`, 아니면 고른 계정 `{provider, path}` 최대 20개와 불리언 3개)을 쓴다. 고른 계정은 기존 `add_account` 를 그대로 거쳐 `login_options` 가 보여 준 파일만 연결하고, 나머지는 기존 Gemini 켜기·시작 시 실행·리셋 알림 설정과 같다. 새 브로커 질문은 없다.
- 계정 연결 API는 네이티브 파일 선택 창 또는 발견한 프로필 목록에서 선택한 파일만 받는다. 새 로그인으로 생성한 파일은 내부 경로로 연결한다.
- 계정 이름 수정(`rename_account`)은 등록된 계정 ID(또는 표시 중인 기본 서비스 키 — 이름만 `names`에 저장)와 제어 문자가 없는 1~40자 이름만 받으며 경로·이메일·토큰은 변경하지 않는다. 순서 변경(`move_account`)은 표시 중인 카드 키와 -1/1 만 받아 `order`(서비스 키·계정 ID 목록)만 저장한다. Gemini 활성화(`set_gemini_enabled`)는 불리언만 받는다. 세 함수는 메인 창의 명시적 브리지 허용 목록에만 공개하며 저장 실패 시 설정을 되돌린다. Gemini는 기본 비활성화이고 켜기 전에는 사용량을 조회하지 않는다.
- 설정 저장은 임시 파일과 원자적 교체를 사용한다. 설정 값과 기록 형식을 검증한다. 기록 가져오기와 추가는 같은 잠금으로 보호한다.
- Windows x64/Python 3.12 의존성은 버전과 배포 파일 SHA-256을 고정했다. 소스 배포만 제공하는 proxy-tools는 고정한 setuptools로 빌드한다. 해시는 다운로드 파일의 동일성을 확인하며 패키지 자체의 무해함을 보장하지 않는다.
- PyInstaller는 허용한 웹 파일만 포함한다. 빌드 후 개인 파일 이름과 리소스 목록을 검사한다. GitHub Actions는 커밋 SHA로 고정하고 빌드에는 읽기 권한만 부여한다. 취약점 검사와 테스트 실패 시 배포 작업을 진행하지 않는다. 태그 빌드는 공개 전 검토할 초안 릴리스로 만든다.

## 로컬 검증

```powershell
python -m venv .venv-release
.venv-release\Scripts\python -m pip install --require-hashes -r requirements-bootstrap.lock
.venv-release\Scripts\python -m pip install --require-hashes --no-build-isolation -r requirements-windows.lock
.venv-release\Scripts\python -m unittest discover -s tests
.venv-release\Scripts\python tools/smoke_webview.py main.html
.venv-release\Scripts\python tools/smoke_webview.py insights.html
.venv-release\Scripts\python -m PyInstaller widget.spec --noconfirm
.venv-release\Scripts\python tools/check_bundle.py dist/QuotaTank.exe
```

`tools/smoke_webview.py`는 개인 계정을 읽지 않고 숨겨진 테스트 창과 모의 데이터로 WebView2 연결, CSP, 외부 요청 및 이동 차단을 확인한다.
취약점 검사는 별도 환경에서 `pip-audit==2.10.1`을 설치하고 `python -m pip_audit -r requirements-windows.lock --no-deps --disable-pip`으로 실행한다.

## 남은 배포 조건과 한계

- 소스와 설치파일은 공개 저장소 하나에서 배포한다([DISTRIBUTION.md](DISTRIBUTION.md)). 태그 배포는 태그와 `VERSION` 이 같을 때만 하고, 릴리스에는 정해진 이름의 산출물과 SHA-256 만 올린다. 릴리스 작업은 저장소 기본 `GITHUB_TOKEN` 만 쓰고 자동 변경 내역을 만들지 않는다. 위젯의 새 버전 확인은 `api.github.com` 최신 릴리스의 태그 번호와 본문(변경 내역)을 읽고(`providers.net.http_json`, 하루 한 번), 받는 곳은 코드에 고정한 릴리스 페이지를 연다. 응답의 주소 값은 쓰지 않는다. 본문은 제어 문자·보이지 않는 서식 문자(방향 바꾸기·폭 없는 문자)·링크 주소·마크다운 기호를 걷어 낸 30줄·1500자 이하의 글자로만 만들어 화면에 `textContent` 로 넣는다(HTML·링크로 해석하지 않는다). 소스(git 폴더)로 실행 중이면 그 폴더를 맞추는 고정 명령(`git -C "<위젯 폴더>" pull --ff-only`, 셸이 따옴표 안에서도 바꾸는 `$`·`` ` ``·`%`·`!` 같은 글자가 든 경로면 보여 주지 않는다)을 보여 주고, 사용자가 누를 때만 클립보드에 넣는다(위젯이 직접 실행하지 않는다). 트레이 메뉴에서 복사할 때는 윈도우 `clip.exe`·맥 `pbcopy` 를 셸 없이 부른다.

- 공개 배포 전 Windows 코드 서명을 적용해야 한다. 인증서 받는 방법, 태그 빌드 서명(`release.yml`의 `sign` 작업), MSIX 호환성 검토는 [SIGNING.md](SIGNING.md)를 따른다. 이 저장소에는 서명 인증서나 개인 키를 보관하지 않는다. 서명을 설정하기 전의 산출물은 서명되지 않았다.
- Python과 PyInstaller 실행파일은 분석·복제·수정될 수 있다. 난독화나 실행파일 내부 암호화는 비밀키 보호 수단으로 취급하지 않는다. 향후 개발자 API 키나 라이선스 권한이 필요하면 서버에서 검증하고 실행파일에 비밀을 넣지 않는다.
- 동일 사용자 권한의 악성코드나 관리자는 로그인 파일, 설정과 실행파일을 바꾸거나 메모리를 읽을 수 있다. 이 위젯은 OS 보안 경계를 대체하지 않는다.
- 자격 증명 브로커와 화면 프로세스는 같은 사용자 권한으로 돈다. 화면 프로세스에서 임의 코드가 실행되면 로그인 파일을 직접 읽을 수 있다. 분리는 WebView 브리지와 화면 코드 경로에서 토큰에 닿는 길을 없애는 것이며 OS 격리가 아니다. 더 강하게 하려면 화면 프로세스를 낮은 권한(AppContainer 등)으로 돌려야 하고, WebView2·트레이와의 호환성 검증이 필요하다.
- 공개 취약점 검사 결과는 검사 시점의 데이터베이스 범위에 한정된다. Windows WebView2와 OS 업데이트도 필요하다. 코드 서명은 게시자 확인 수단이며 취약점이 없다는 보증이 아니다.
- Windows를 대상으로 실제 실행 검증했다. macOS 전용 네이티브 메시지·이동 방어와 실기 검증, 서명·공증은 별도 작업이다. Windows 잠금 파일을 macOS에 사용하면 안 된다.

참고: [pywebview API](https://pywebview.flowrl.com/api/), [pywebview 보안 안내](https://pywebview.flowrl.com/guide/security).
