# 📋 실시간 협업 보드 (realtime-board)

패들렛(Padlet) 스타일의 **실시간 협업 보드 전용 웹앱**입니다. 설치·로그인 없이 QR 코드 하나로 관객을 초대해 스티키노트에 글·사진을 붙이고, 반응·댓글로 소통할 수 있습니다. 게임·방·점수 기능은 들어 있지 않은 보드 전용 독립 앱입니다.

- **라이브 주소**: <https://realtime-board-production.up.railway.app/board>
- **데모 보드**: <https://realtime-board-production.up.railway.app/board/f1feee1b> (`🎉 실시간 협업 보드 체험` — 테스트용 데모 보드)
- **보드 목록**: `/board`
- **보드 화면**: `/board/<8자리 보드 ID>`
- **상태 확인**: `/healthz`

> Railway 무료 플랜의 컨테이너 파일시스템은 영구적이지 않아 재시작·재배포 시 데모 보드와 데이터가 초기화될 수 있습니다.

## 미리보기

| 담벼락 보기 (1280×720) | 모바일 보기 (390×844) |
| --- | --- |
| ![담벼락 보기](live-board-wall.png) | ![모바일 보기](live-board-mobile.png) |

## 기능

- **무료 3개 제한 없음** — 원하는 만큼 보드를 만들 수 있습니다.
- **보드 만들기** — 제목, 설명, 레이아웃(담벼락 · 열 · 타임라인 3종), 배경 테마(6종), 열(섹션) 이름, 호스트 PIN.
- **글·사진** — 6색 카드, 사진은 브라우저에서 자동 리사이즈 후 업로드(최대 1.5MB, JPG·PNG·WEBP), 사진 크게 보기.
- **실시간 소통** — 이모지 반응 4종(❤️👍👏🎉), 댓글, 접속자 수 표시, Socket.IO 실시간 반영.
- **레이아웃 전환** — 담벼락(메이슨리) · 열(칼럼) · 타임라인을 실시간으로 변경.
- **공유** — 대형 QR 모달(서버에서 SVG 직접 생성, 외부 CDN 없음), 링크 복사, 전체화면 발표 모드.
- **호스트 PIN 모더레이션** — 글 고정(Pin)·수정·삭제, 댓글 삭제, 승인 모드(승인 대기함), 작성 잠금, 보드 설정 변경, PIN 변경, 전체 삭제.
- **내보내기** — JSON · CSV(엑셀용 BOM 포함).
- **보드 삭제** — 호스트 PIN 확인 후 보드와 첨부 사진까지 삭제.
- **욕설 필터** — 제목·설명·섹션·글·댓글·이름에 간단한 욕설 필터 적용.

## 실행

```bash
pip install -r requirements.txt
python app.py            # http://localhost:3000/board
```

배포용(gunicorn):

```bash
sh -c 'exec gunicorn --worker-class gthread --workers 1 --threads 128 --timeout 120 --bind 0.0.0.0:${PORT:-3000} app:app'
```

## 테스트

```bash
python -m unittest discover -s tests -p "test_*.py"
```

서버를 임시 포트 + 임시 데이터 폴더로 실제 기동해 REST API와 Socket.IO 실시간 전파를 검증합니다. (11개 테스트)

## 환경변수

| 이름 | 기본값 | 설명 |
| --- | --- | --- |
| `PORT` | `3000` | 서버 포트 |
| `HOST` | `0.0.0.0` | 바인딩 주소 |
| `PUBLIC_URL` | (없음) | QR·공유 링크에 넣을 공개 주소 강제 지정 |
| `BOARD_DATA_FILE` | `data/boards.json` | 보드 데이터 JSON 파일 경로 |
| `BOARD_UPLOAD_DIR` | `data/uploads` | 첨부 사진 저장 폴더 |
| `TRUST_PROXY` | `1` | 리버스 프록시의 `X-Forwarded-*` 헤더 신뢰 |

## 저장 구조와 한계

- 보드 데이터는 서버 로컬 파일 `data/boards.json`에 원자적으로 저장하고, 사진은 `data/uploads/`에 파일로 저장합니다.
- **무료 서버(Railway 무료 플랜)의 컨테이너 파일시스템은 영구적이지 않습니다.** 재배포·재시작(무료 플랜은 일정 시간 접속이 없으면 슬립) 시 보드·글·사진 데이터가 초기화될 수 있습니다. 오래 보존할 자료는 호스트 모드의 **CSV/JSON 내보내기**로 백업해 주세요.
- 영구 보존이 필요하면 Railway 볼륨을 붙이거나 외부 DB(SQLite + 볼륨, Postgres 등)로 옮겨야 합니다.
- 실시간 접속자 수 등 일부 상태는 메모리에 있으므로 gunicorn 워커는 1개(`--workers 1 --threads 128`)로 띄웁니다.
- 외부 CDN을 쓰지 않습니다(Socket.IO 클라이언트 로컬 번들, QR은 서버에서 생성).

## 구조

```
app.py                Flask + Socket.IO 초기화, / → /board, /api/qr.svg, /healthz
board.py              보드 Blueprint + REST API + Socket.IO 이벤트 + JSON 파일 저장소
engine/profanity.py   욕설 필터
engine/qr_svg.py      QR SVG 생성 (qrcode 패키지)
engine/url_utils.py   공개 주소(origin) 계산
templates/            board_list.html · board.html · board_404.html
static/css/board.css
static/js/board.js · board_list.js
static/vendor/socket.io.min.js
static/favicon.svg
tests/test_board.py
Procfile · Dockerfile · requirements.txt
```
