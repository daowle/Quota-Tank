# 개발 계획

순서는 바뀔 수 있다. 의견과 제안은 Issues 로 받는다.

## v0.1.x — 안정화

- 관리자 권한으로 뜬 예전 위젯도 실행 중으로 본다 (`main` 에 반영, v0.1.1 에 포함).
- 버그 제보 양식(`.github/ISSUE_TEMPLATE`)을 만들고 설치 성공률·오류를 모은다.
- README 에 실제 화면 GIF 와 영어 소개를 넣는다.
- Python 이 없는 새 PC 에서 토큰 만료·API 변경·네트워크 실패를 검증한다.
- Actions 의 Node 20 경고: `actions/checkout`·`upload-artifact` 를 Node 24 버전의 커밋 SHA 로 올린다.

## v0.2 — 알림과 편의

- **업데이트 확인**: GitHub Releases 의 최신 버전과 비교해 알려 준다(구현됨). 자동 설치는 하지 않는다.
- **폰 알림**(선택, 기본 꺼짐): 리셋·한도 임박 알림을 ntfy 로 보낸다. 사용률 숫자만 보내고 이메일·계정 이름은 보내지 않는다.
  외부로 나가는 요청이 새로 생기므로 `providers.net.http_json` 을 거치고 `SECURITY.md` 를 함께 고친다.
- **기기별 사용량**: 이 PC 의 Claude Code·Codex 로그에서 토큰을 세어 "이 PC 에서 쓴 양"을 보여 준다.
  한 사람이 데스크톱·노트북을 같이 쓸 때 어느 기기에서 많이 썼는지 본다. 여러 PC 합산은 동기화 방법을 정한 뒤 선택 기능으로 한다.
- 추가 계정의 별도 프로필 기록도 비용 집계에 넣는다.
- **공유 사용량 나눠 보기**(Claude, 기본 꺼짐): 5시간·주간 사용률을 "이 PC 에서 내가 쓴 몫"과 "다른 곳"으로 나눈다([설계](docs/plans/shared-usage-split.md)).
  남은 일: Max 5배·20배 실측, Fable 등 다른 모델 가중치 확인, Codex·추가 계정 확대, 내 다른 기기 합치기(위 "기기별 사용량"과 함께).

## v0.3 — 배포 확대 (무료 경로)

- **Microsoft Store**(MSIX): [SIGNING.md](SIGNING.md)의 "실기 확인 필요" 항목을 먼저 확인한다. 스토어가 서명하고 업데이트한다.
- 오픈소스용 무료 코드 서명(예: SignPath Foundation)을 신청해 윈도우 경고를 없앤다([SIGNING.md](SIGNING.md)). 지원 조건은 신청 전에 확인한다.
- **winget** 등록.
- Intel 맥 빌드.
- 맥에서 Claude 추가 계정 지원(로그인 정보가 키체인에 있다).

## 나중에 (비용이나 조건이 필요한 것)

- Apple Developer ID 서명·공증(연 99달러) → 맥 경고 제거, Homebrew cask.
- 화면 프로세스를 낮은 권한(AppContainer)으로 돌리기([SECURITY.md](SECURITY.md) 한계 항목).
- 화면 문구 다국어(영어).
