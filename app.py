"""📋 실시간 협업 보드 — Flask + Flask-SocketIO 서버 (보드 전용 독립 앱).

실행:
    python app.py            (로컬: http://localhost:3000/board)
    gunicorn -w 1 --threads 128 -b 0.0.0.0:$PORT app:app   (클라우드 배포용, Dockerfile 참고)

환경변수:
    PORT              서버 포트 (기본 3000)
    HOST              바인딩 주소 (기본 0.0.0.0)
    PUBLIC_URL        QR에 넣을 공개 주소 강제 지정 (예: https://my-board.up.railway.app)
    BOARD_DATA_FILE   보드 JSON 저장 경로 (기본 data/boards.json)
    BOARD_UPLOAD_DIR  사진 저장 폴더 (기본 data/uploads)
    TRUST_PROXY       기본 1 — Railway 등 리버스 프록시의 X-Forwarded-* 헤더를 신뢰

이 앱에는 게임·방·점수 기능이 전혀 없다. 보드 목록(/board), 보드 화면(/board/<id>),
보드 API(/board/api/...), QR 이미지(/api/qr.svg), 상태 확인(/healthz)만 제공한다.
"""
from __future__ import annotations

import os
import time

from flask import Flask, Response, abort, jsonify, redirect, request
from flask_socketio import SocketIO
from werkzeug.middleware.proxy_fix import ProxyFix

from board import init_board as init_board_feature
from engine import qr_svg

START_TIME = time.time()

app = Flask(__name__, static_folder="static", template_folder="templates")
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.config["TEMPLATES_AUTO_RELOAD"] = True

socketio = SocketIO(
    app,
    async_mode="threading",
    cors_allowed_origins="*",
    ping_interval=15,
    ping_timeout=25,
    logger=False,
    engineio_logger=False,
)

# Railway 같은 리버스 프록시 뒤에서 https 주소·호스트를 올바르게 인식 (trust proxy)
if os.environ.get("TRUST_PROXY", "1") != "0":
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1, x_prefix=1)

# 📋 실시간 협업 보드 (/board, /board/<id>, /board/api/...)
board_store = init_board_feature(app, socketio)


@app.route("/")
def index():
    qs = request.query_string.decode("utf-8", "ignore")
    return redirect("/board" + ("?" + qs if qs else ""))


@app.route("/api/qr.svg")
def api_qr_svg():
    """보드 공유 QR 코드 SVG (외부 CDN 없이 서버에서 생성)."""
    data = request.args.get("data")
    if not data:
        abort(400)
    if len(data) > 512:
        abort(400)
    svg = qr_svg.make_qr_svg(data)
    resp = Response(svg, mimetype="image/svg+xml")
    resp.headers["Cache-Control"] = "no-store, max-age=0"
    return resp


@app.route("/favicon.ico")
def favicon():
    return redirect("/static/favicon.svg", code=301)


@app.route("/healthz")
def healthz():
    with board_store.lock:
        boards = len(board_store.boards)
        posts = sum(len(b.get("posts") or []) for b in board_store.boards.values())
    return jsonify({
        "ok": True,
        "status": "ok",
        "app": "realtime-board",
        "boards": boards,
        "posts": posts,
        "uptime": int(time.time() - START_TIME),
        "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })


# ===========================================================================
# Socket.IO — 보드 접속자 정리
# ===========================================================================
@socketio.on("disconnect")
def on_disconnect():
    try:
        board_store.cleanup_sid(request.sid)
    except Exception:
        pass


def _print_banner(port: int):
    print("=" * 62)
    print("  📋  실시간 협업 보드 서버가 시작되었습니다!")
    print("=" * 62)
    print(f"  📋  보드 목록   : http://localhost:{port}/board")
    print(f"  ❤️  상태 확인   : http://localhost:{port}/healthz")
    print("=" * 62)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "3000"))
    host = os.environ.get("HOST", "0.0.0.0")
    _print_banner(port)
    socketio.run(app, host=host, port=port, debug=False, use_reloader=False, allow_unsafe_werkzeug=True)
