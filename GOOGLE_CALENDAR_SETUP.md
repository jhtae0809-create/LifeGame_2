# Google Calendar API 연결 방법 (약 15분)

봇이 Google 캘린더에 일정을 **직접 쓰려면** 필요하다 (할 일 추가, agent의 "캘린더에 넣어줘").
읽기는 지금 iCal 주소로 이미 된다.

## 네가 할 일
1. **프로젝트 만들기**
   - https://console.cloud.google.com 접속
   - 맨 위 프로젝트 선택 → **새 프로젝트** → 이름 `LifeGame` → 만들기 → 만든 프로젝트 선택
2. **Calendar API 켜기**
   - 왼쪽 메뉴 → **API 및 서비스 → 라이브러리** → "Google Calendar API" 검색 → **사용**
3. **동의 화면 (Google Auth Platform)**
   - 왼쪽 메뉴 → **API 및 서비스 → OAuth 동의 화면** (또는 "Google 인증 플랫폼") → **시작하기**
   - 앱 이름 `LifeGame`, 지원 이메일 = 내 Gmail
   - 대상(Audience): **외부(External)**
   - 연락처 이메일 = 내 Gmail → 동의 → 만들기
4. **테스트 사용자 추가**
   - **대상(Audience)** 메뉴 → 테스트 사용자 → **사용자 추가** → 내 Gmail 입력 → 저장
5. **OAuth 클라이언트 만들기**
   - **클라이언트(Clients)** 메뉴 → **클라이언트 만들기**
   - 애플리케이션 유형: **데스크톱 앱**, 이름 아무거나 → 만들기
   - 뜨는 창에서 **JSON 다운로드**
6. **파일 옮기기**
   - 받은 파일(`client_secret_….json`) 이름을 `google_oauth.json`으로 바꿔서 `~/projects/LifeGame_v2/`에 넣기
   - 채팅에 내용 붙여넣지 말 것. 파일만 넣으면 됨
7. **로그인 한 번**
   - 터미널에서:
     ```bash
     cd ~/projects/LifeGame_v2 && .venv/bin/python -m processor.gcal auth
     ```
   - 브라우저가 뜨면 내 계정 선택
   - "Google에서 확인하지 않은 앱" 경고 → **고급 → LifeGame(으)로 이동** (내가 만든 앱이라 괜찮음)
   - 캘린더 일정 권한 **허용** → "Signed in" 뜨면 끝
8. 나한테 "됐어"라고 말하기 → 내가 `python -m processor.gcal check`로 확인하고 연결

## 알아둘 것
- 권한은 **캘린더 일정 읽기·쓰기만** 받는다. 메일, 드라이브 등은 못 본다.
- 로그인 정보는 `google_token.json`에 저장된다 (내 맥에만, git 제외, 나만 읽기 권한).
- 앱이 "테스트" 상태면 **로그인이 7일마다 만료**된다. 12/7 발표에는 문제없다.
  계속 쓰려면 동의 화면에서 **앱 게시(프로덕션으로 푸시)** 를 누르면 된다 (심사 없이 본인 사용 가능, 경고 화면만 뜸).
- 연결을 끊고 싶으면: https://myaccount.google.com/permissions 에서 LifeGame 삭제 + `google_token.json` 삭제.

## 문제 해결
- **`Error 400: redirect_uri_mismatch`** → OAuth 클라이언트 유형이 "웹 애플리케이션"이다 (예: n8n용으로 만든 것).
  사용자 인증 정보에서 **데스크톱 앱** 클라이언트를 새로 만들어 JSON을 받아 `google_oauth.json`을 덮어쓴다.
  확인법: JSON 맨 앞 키가 `"installed"`면 맞고 `"web"`이면 틀린 것.
