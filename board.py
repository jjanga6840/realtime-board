"""📋 패들렛(Padlet) 스타일 실시간 협업 보드 — 보드 전용 독립 앱의 핵심 모듈.

Flask 앱(app.py)에 `/board` 페이지와 REST·Socket.IO API 를 등록한다.
- 무료 3개 제한 없음: 원하는 만큼 보드를 만들 수 있다.
- 레이아웃 3종(담벼락 wall / 열 columns / 타임라인 timeline) 실시간 전환.
- 글·사진(클라이언트 리사이즈 후 최대 1.5MB data URL)·이모지 반응·댓글·고정(Pin).
- 호스트 PIN 모더레이션: 임의 삭제·고정·승인 모드·작성 잠금·설정·전체 삭제·내보내기(JSON/CSV).
- 욕설 필터는 engine.profanity 를 사용한다.
- 외부 CDN 없음(로컬 정적 자원 + 서버 생성 /api/qr.svg).

저장 구조와 한계
- 보드 데이터: JSON 파일(BOARD_DATA_FILE, 기본 `data/boards.json`)에 원자적으로(임시 파일 → replace) 저장.
- 사진: `BOARD_UPLOAD_DIR`(기본 `data/uploads/`)에 파일로 저장하고 `/board/media/<file>` 로 제공.
- Railway 무료 플랜 등 컨테이너 파일시스템은 영구적이지 않으므로 **재배포/재시작 시 초기화될 수 있다**.
  영구 보존이 필요하면 영속 볼륨이나 외부 DB(SQLite 파일 + 볼륨, Postgres 등) 연결이 필요하다.
"""
from __future__ import annotations

import base64
import csv
import datetime
import hashlib
import io
import json
import os
import re
import secrets
import threading
import time

from flask import Blueprint, Response, abort, jsonify, render_template, request, send_from_directory
from flask_socketio import join_room, leave_room
from werkzeug.security import check_password_hash, generate_password_hash

from engine import profanity, url_utils

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------------------
# 상수 / 메타데이터
# ---------------------------------------------------------------------------
LAYOUT_META = [
    {"id": "wall", "emoji": "🧱", "label": "담벼락", "desc": "스티키노트를 자유롭게 붙이는 메이슨리 그리드"},
    {"id": "columns", "emoji": "🗂️", "label": "열", "desc": "섹션(열)별로 나눠 정리하는 칼럼 보드"},
    {"id": "timeline", "emoji": "🕘", "label": "타임라인", "desc": "시간 순서대로 흐르는 피드"},
]
LAYOUTS = tuple(m["id"] for m in LAYOUT_META)

THEME_META = [
    {"id": "sunrise", "emoji": "🌅", "label": "선셋", "swatch": "#ffe1d0"},
    {"id": "ocean", "emoji": "🌊", "label": "오션", "swatch": "#cfe7ff"},
    {"id": "mint", "emoji": "🌿", "label": "민트", "swatch": "#c8f2dd"},
    {"id": "grape", "emoji": "🍇", "label": "포도", "swatch": "#e2d4ff"},
    {"id": "sand", "emoji": "🏖️", "label": "샌드", "swatch": "#ffe9bd"},
    {"id": "night", "emoji": "🌙", "label": "나이트", "swatch": "#232052"},
]
THEME_IDS = tuple(m["id"] for m in THEME_META)

CARD_COLORS = ("yellow", "pink", "mint", "sky", "lavender", "orange")
REACTION_META = [
    {"id": "heart", "emoji": "❤️", "label": "하트"},
    {"id": "like", "emoji": "👍", "label": "좋아요"},
    {"id": "clap", "emoji": "👏", "label": "박수"},
    {"id": "party", "emoji": "🎉", "label": "축하"},
]
REACTIONS = tuple(r["id"] for r in REACTION_META)

MAX_TITLE = 60
MAX_DESC = 200
MAX_TEXT = 500
MAX_AUTHOR = 20
MAX_COMMENT = 200
MAX_COLUMN_NAME = 20
MAX_COLUMNS = 5
MAX_IMAGE_BYTES = int(1.5 * 1024 * 1024)  # 1.5MB (data URL 디코딩 후 기준)
MAX_POSTS = 1000
MAX_BOARDS = 200
DEFAULT_COLUMNS = ["아이디어", "질문", "공유"]
PROFANITY_MSG = "사용할 수 없는 표현이 들어 있어요. 다시 써 주세요."

_IMAGE_DATAURL_RE = re.compile(r"^data:image/(jpeg|jpg|png|webp);base64,([A-Za-z0-9+/=\s]+)$", re.IGNORECASE | re.DOTALL)
_MEDIA_NAME_RE = re.compile(r"^[a-f0-9]{16}\.(jpg|png|webp)$")


# ---------------------------------------------------------------------------
# 작은 유틸
# ---------------------------------------------------------------------------
def _now_ms() -> int:
    return int(time.time() * 1000)


def _new_id(prefix: str) -> str:
    return prefix + secrets.token_hex(4)  # 예: p1a2b3c4d (10자)


def _clean_line(text) -> str:
    return " ".join(str(text or "").split())


def _clean_multiline(text) -> str:
    """줄바꿈은 살리되 줄마다 앞뒤·연속 공백을 정리하고 빈 줄이 2개 이상 이어지면 하나로 줄인다."""
    t = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [_clean_line(ln) for ln in t.split("\n")]
    out: list[str] = []
    blank = 0
    for ln in lines:
        if not ln:
            blank += 1
            if blank <= 1:
                out.append("")
        else:
            blank = 0
            out.append(ln)
    return "\n".join(out).strip()


def _token_hash(token) -> str:
    """브라우저 localStorage 토큰의 해시(원문은 저장하지 않는다)."""
    return hashlib.sha256(("qrr-board-v1:" + str(token or "")).encode("utf-8")).hexdigest()[:24]


def _clamp_int(v, lo: int, hi: int, default: int = 0) -> int:
    try:
        n = int(float(v))
    except Exception:
        return default
    return max(lo, min(hi, n))


def _pin_ok(board: dict, pin) -> bool:
    pin = str(pin or "").strip()
    if not pin or not board.get("pinHash"):
        return False
    try:
        return check_password_hash(board["pinHash"], pin)
    except Exception:
        return False


def _parse_columns(raw):
    """섹션(열) 목록을 정리한다. 잘못되면 None."""
    if raw is None:
        return list(DEFAULT_COLUMNS)
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, (list, tuple)):
        return None
    cols: list[str] = []
    for item in raw:
        name = _clean_line(item)[:MAX_COLUMN_NAME]
        if name and name not in cols:
            cols.append(name)
    if not cols:
        return None
    return cols[:MAX_COLUMNS]


def _sniff_image(raw: bytes) -> str:
    if raw[:3] == b"\xff\xd8\xff":
        return "jpg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return ""


def _decode_image(data_url):
    """data URL 사진을 검증·디코딩한다. 성공 시 (True, (bytes, ext)), 실패 시 (False, (code, message))."""
    if not isinstance(data_url, str):
        return False, ("invalid_image", "사진 형식이 올바르지 않아요.")
    m = _IMAGE_DATAURL_RE.match(data_url.strip())
    if not m:
        return False, ("invalid_image", "JPG·PNG·WEBP 사진만 올릴 수 있어요.")
    declared = (m.group(1) or "").lower()
    declared = "jpg" if declared in ("jpeg", "jpg") else declared
    b64 = re.sub(r"\s+", "", m.group(2))
    if not b64:
        return False, ("invalid_image", "사진이 비어 있어요.")
    # 대략적인 크기 선체크 (base64 는 원본의 약 4/3)
    if len(b64) * 3 // 4 > MAX_IMAGE_BYTES + 4:
        return False, ("image_too_large", "사진은 1.5MB 이하로 줄여서 올려 주세요.")
    try:
        raw = base64.b64decode(b64, validate=True)
    except Exception:
        return False, ("invalid_image", "사진 데이터를 읽지 못했어요.")
    if not raw:
        return False, ("invalid_image", "사진이 비어 있어요.")
    if len(raw) > MAX_IMAGE_BYTES:
        return False, ("image_too_large", "사진은 1.5MB 이하로 줄여서 올려 주세요.")
    ext = _sniff_image(raw)
    if not ext:
        return False, ("invalid_image", "JPG·PNG·WEBP 사진만 올릴 수 있어요.")
    if ext != declared:
        # 확장자 선언과 실제 내용이 다르면 실제 형식을 따른다(둘 다 허용 목록 안).
        pass
    return True, (raw, ext)


def _iso_utc(ms: int) -> str:
    return datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _kst(ms: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(ms / 1000 + 9 * 3600))


def _err(code: str, message: str, status: int = 400, **extra):
    return jsonify({"ok": False, "error": code, "message": message, **extra}), status


# ---------------------------------------------------------------------------
# JSON 파일 저장소 (스레드 락 + 원자적 쓰기)
# ---------------------------------------------------------------------------
class BoardStore:
    def __init__(self, data_file: str, upload_dir: str):
        self.data_file = data_file
        self.upload_dir = upload_dir
        self.lock = threading.RLock()
        self.boards: dict[str, dict] = {}
        self.sids: dict[str, str] = {}
        self.presence: dict[str, set] = {}
        os.makedirs(os.path.dirname(os.path.abspath(data_file)) or ".", exist_ok=True)
        os.makedirs(upload_dir, exist_ok=True)
        self._load()

    def _load(self):
        try:
            with open(self.data_file, "r", encoding="utf-8") as f:
                obj = json.load(f)
            rows = obj.get("boards") if isinstance(obj, dict) else None
            if isinstance(rows, list):
                for b in rows:
                    if isinstance(b, dict) and b.get("id"):
                        b.setdefault("posts", [])
                        b.setdefault("columns", list(DEFAULT_COLUMNS))
                        b.setdefault("locked", False)
                        b.setdefault("approval", False)
                        b.setdefault("theme", "sunrise")
                        b.setdefault("layout", "wall")
                        self.boards[b["id"]] = b
        except FileNotFoundError:
            pass
        except Exception as exc:  # 손상 파일이 있어도 앱은 뜨도록
            print(f"[board] 데이터 파일을 읽지 못했습니다 ({self.data_file}): {exc}")

    def save(self):
        """반드시 self.lock 안에서 호출한다."""
        tmp = self.data_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "savedAt": _iso_utc(_now_ms()), "boards": list(self.boards.values())},
                      f, ensure_ascii=False)
        os.replace(tmp, self.data_file)

    def remove_file(self, url: str):
        """게시글 사진 파일을 지운다. url 은 '/board/media/<name>' 형태."""
        if not url or not url.startswith("/board/media/"):
            return
        name = url[len("/board/media/"):]
        if not _MEDIA_NAME_RE.match(name):
            return
        try:
            os.remove(os.path.join(self.upload_dir, name))
        except FileNotFoundError:
            pass
        except Exception as exc:
            print(f"[board] 사진 삭제 실패 {name}: {exc}")


# ---------------------------------------------------------------------------
# 직렬화
# ---------------------------------------------------------------------------
def _public_meta(b: dict) -> dict:
    return {
        "id": b["id"],
        "title": b["title"],
        "desc": b.get("desc", ""),
        "layout": b["layout"],
        "theme": b["theme"],
        "columns": list(b.get("columns") or []),
        "locked": bool(b.get("locked")),
        "approval": bool(b.get("approval")),
        "createdAt": b["createdAt"],
        "updatedAt": b.get("updatedAt", b["createdAt"]),
    }


def _public_post(p: dict, th: str = "", host: bool = False) -> dict:
    owner = p.get("ownerHash", "")
    mine = bool(th and owner == th)
    reacts = p.get("reactions") or {}
    comments = []
    for c in p.get("comments") or []:
        c_mine = bool(th and c.get("ownerHash") == th)
        comments.append({
            "id": c["id"],
            "text": c["text"],
            "author": c["author"],
            "createdAt": c["createdAt"],
            "mine": c_mine,
            "canDelete": bool(host or c_mine),
        })
    return {
        "id": p["id"],
        "text": p.get("text", ""),
        "color": p.get("color", "yellow"),
        "author": p.get("author", "익명"),
        "section": p.get("section", ""),
        "createdAt": p["createdAt"],
        "updatedAt": p.get("updatedAt", p["createdAt"]),
        "pinned": bool(p.get("pinned")),
        "approved": bool(p.get("approved", True)),
        "image": p.get("image", ""),
        "imageW": p.get("imageW", 0),
        "imageH": p.get("imageH", 0),
        "reactions": {k: len(reacts.get(k, [])) for k in REACTIONS},
        "myReactions": [k for k in REACTIONS if th and th in reacts.get(k, [])],
        "comments": comments,
        "commentCount": len(comments),
        "mine": mine,
        "canEdit": bool(host or mine),
        "canDelete": bool(host or mine),
    }


def _public_board(b: dict, host: bool = False, token: str = "") -> dict:
    th = _token_hash(token) if token else ""
    posts = []
    for p in b.get("posts") or []:
        if not p.get("approved", True) and not host:
            continue
        posts.append(_public_post(p, th, host))
    data = _public_meta(b)
    data.update({
        "posts": posts,
        "postCount": sum(1 for p in b.get("posts") or [] if p.get("approved", True)),
        "pendingCount": sum(1 for p in b.get("posts") or [] if not p.get("approved", True)),
    })
    return data


def _summary(b: dict) -> dict:
    return {
        "id": b["id"],
        "title": b["title"],
        "desc": b.get("desc", ""),
        "layout": b["layout"],
        "theme": b["theme"],
        "locked": bool(b.get("locked")),
        "postCount": sum(1 for p in b.get("posts") or [] if p.get("approved", True)),
        "createdAt": b["createdAt"],
        "updatedAt": b.get("updatedAt", b["createdAt"]),
    }


# ---------------------------------------------------------------------------
# 블루프린트 + Socket.IO 등록
# ---------------------------------------------------------------------------
def init_board(app, socketio):
    """app.py 에서 호출. 보드 라우트·Socket.IO 이벤트를 등록하고 store 를 돌려준다."""
    data_file = os.environ.get("BOARD_DATA_FILE") or os.path.join(BASE_DIR, "data", "boards.json")
    upload_dir = os.environ.get("BOARD_UPLOAD_DIR") or os.path.join(os.path.dirname(os.path.abspath(data_file)), "uploads")
    store = BoardStore(data_file, upload_dir)
    bp = Blueprint("board", __name__)

    def _room(bid: str) -> str:
        return f"board:{bid}"

    def _host_room(bid: str) -> str:
        return f"board-host:{bid}"

    def _get_board(bid):
        return store.boards.get(str(bid or ""))

    def _find_post(b, pid):
        for p in b.get("posts") or []:
            if p["id"] == pid:
                return p
        return None

    def _find_comment(b, cid):
        for p in b.get("posts") or []:
            for c in p.get("comments") or []:
                if c["id"] == cid:
                    return p, c
        return None, None

    def _unique_board_id() -> str:
        while True:
            bid = secrets.token_hex(4)  # 8자 hex
            if bid not in store.boards:
                return bid

    # ------------------------------------------------------------- 페이지
    @bp.route("/board")
    def board_list_page():
        boot = {
            "layouts": LAYOUT_META,
            "themes": THEME_META,
            "maxTitle": MAX_TITLE,
            "maxDesc": MAX_DESC,
            "maxColumns": MAX_COLUMNS,
        }
        return render_template("board_list.html", boot=boot)

    @bp.route("/board/<board_id>")
    def board_page(board_id):
        b = _get_board(board_id)
        if b is None:
            return render_template("board_404.html", board_id=board_id), 404
        origin = url_utils.get_public_origin(request)
        share_url = f"{origin}/board/{b['id']}"
        boot = {
            "boardId": b["id"],
            "shareUrl": share_url,
            "layouts": LAYOUT_META,
            "themes": THEME_META,
            "reactions": REACTION_META,
            "cardColors": list(CARD_COLORS),
            "limits": {
                "text": MAX_TEXT,
                "author": MAX_AUTHOR,
                "comment": MAX_COMMENT,
                "imageBytes": MAX_IMAGE_BYTES,
            },
        }
        return render_template("board.html", boot=boot)

    # ------------------------------------------------------------- 보드 API
    @bp.route("/board/api/boards", methods=["GET", "POST"])
    def api_boards():
        if request.method == "GET":
            with store.lock:
                rows = sorted(store.boards.values(), key=lambda b: b["createdAt"], reverse=True)
                out = [_summary(b) for b in rows]
            return jsonify({"ok": True, "boards": out})

        data = request.get_json(silent=True) or {}
        title = _clean_line(data.get("title"))
        if not title:
            return _err("title_required", "보드 제목을 입력해 주세요.")
        if len(title) > MAX_TITLE:
            return _err("title_too_long", f"제목은 {MAX_TITLE}자까지 쓸 수 있어요.")
        desc = _clean_multiline(data.get("desc"))
        if len(desc) > MAX_DESC:
            return _err("desc_too_long", f"설명은 {MAX_DESC}자까지 쓸 수 있어요.")
        if profanity.contains_profanity(title) or profanity.contains_profanity(desc):
            return _err("profanity", PROFANITY_MSG)
        layout = str(data.get("layout") or "wall")
        if layout not in LAYOUTS:
            return _err("invalid_layout", "지원하지 않는 레이아웃이에요.")
        theme = str(data.get("theme") or "sunrise")
        if theme not in THEME_IDS:
            return _err("invalid_theme", "지원하지 않는 배경 테마예요.")
        pin = str(data.get("pin") or "").strip()
        if not re.fullmatch(r"\d{4,8}", pin):
            return _err("invalid_pin", "호스트 PIN은 숫자 4~8자리로 정해 주세요.")
        columns = _parse_columns(data.get("columns") if "columns" in data else None)
        if columns is None:
            return _err("invalid_columns", "섹션 이름을 1~5개로 적어 주세요.")
        if any(profanity.contains_profanity(c) for c in columns):
            return _err("profanity", PROFANITY_MSG)

        with store.lock:
            if len(store.boards) >= MAX_BOARDS:
                return _err("too_many_boards", "보드가 너무 많아요. 쓰지 않는 보드를 정리해 주세요.")
            bid = _unique_board_id()
            now = _now_ms()
            b = {
                "id": bid,
                "title": title,
                "desc": desc,
                "layout": layout,
                "theme": theme,
                "pinHash": generate_password_hash(pin),
                "columns": columns,
                "locked": False,
                "approval": False,
                "posts": [],
                "createdAt": now,
                "updatedAt": now,
            }
            store.boards[bid] = b
            store.save()
            summary = _summary(b)
        return jsonify({"ok": True, "id": bid, "url": f"/board/{bid}", "board": summary})

    @bp.route("/board/api/boards/<board_id>", methods=["GET"])
    def api_board_get(board_id):
        token = str(request.args.get("token") or "").strip()
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            data = _public_board(b, host=False, token=token)
        data.update({"host": False, "readerKey": _token_hash(token) if token else "", "serverNow": _now_ms()})
        return jsonify({"ok": True, "board": data})

    @bp.route("/board/api/boards/<board_id>", methods=["DELETE"])
    def api_board_delete(board_id):
        data = request.get_json(silent=True) or {}
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            if not _pin_ok(b, data.get("pin")):
                return _err("forbidden", "호스트 PIN이 필요해요.", 403)
            files = [p.get("image", "") for p in b.get("posts") or []]
            store.boards.pop(board_id, None)
            store.save()
        for f in files:
            store.remove_file(f)
        payload = {"boardId": board_id}
        socketio.emit("board:deleted", payload, to=_room(board_id))
        socketio.emit("board:deleted", payload, to=_host_room(board_id))
        return jsonify({"ok": True})

    @bp.route("/board/api/boards/<board_id>/settings", methods=["POST"])
    def api_board_settings(board_id):
        data = request.get_json(silent=True) or {}
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            if not _pin_ok(b, data.get("pin")):
                return _err("forbidden", "호스트 PIN이 필요해요.", 403)

            changes: dict = {}
            if "title" in data:
                title = _clean_line(data.get("title"))
                if not title:
                    return _err("title_required", "보드 제목을 입력해 주세요.")
                if len(title) > MAX_TITLE:
                    return _err("title_too_long", f"제목은 {MAX_TITLE}자까지 쓸 수 있어요.")
                changes["title"] = title
            if "desc" in data:
                desc = _clean_multiline(data.get("desc"))
                if len(desc) > MAX_DESC:
                    return _err("desc_too_long", f"설명은 {MAX_DESC}자까지 쓸 수 있어요.")
                changes["desc"] = desc
            if "layout" in data:
                layout = str(data.get("layout") or "")
                if layout not in LAYOUTS:
                    return _err("invalid_layout", "지원하지 않는 레이아웃이에요.")
                changes["layout"] = layout
            if "theme" in data:
                theme = str(data.get("theme") or "")
                if theme not in THEME_IDS:
                    return _err("invalid_theme", "지원하지 않는 배경 테마예요.")
                changes["theme"] = theme
            if "locked" in data:
                changes["locked"] = bool(data.get("locked"))
            if "approval" in data:
                changes["approval"] = bool(data.get("approval"))
            if "columns" in data:
                columns = _parse_columns(data.get("columns"))
                if columns is None:
                    return _err("invalid_columns", "섹션 이름을 1~5개로 적어 주세요.")
                changes["columns"] = columns
            new_pin = str(data.get("newPin") or "").strip()
            if new_pin and not re.fullmatch(r"\d{4,8}", new_pin):
                return _err("invalid_pin", "새 호스트 PIN은 숫자 4~8자리로 정해 주세요.")

            for k in ("title", "desc"):
                if k in changes and profanity.contains_profanity(changes[k]):
                    return _err("profanity", PROFANITY_MSG)
            if "columns" in changes and any(profanity.contains_profanity(c) for c in changes["columns"]):
                return _err("profanity", PROFANITY_MSG)

            b.update(changes)
            if new_pin:
                b["pinHash"] = generate_password_hash(new_pin)
            b["updatedAt"] = _now_ms()
            store.save()
            payload = _public_meta(b)
        socketio.emit("board:settings", payload, to=_room(board_id))
        return jsonify({"ok": True, "board": payload})

    # ------------------------------------------------------------- 게시글 API
    @bp.route("/board/api/boards/<board_id>/posts", methods=["POST"])
    def api_post_create(board_id):
        data = request.get_json(silent=True) or {}
        token = str(data.get("token") or "").strip()
        if not (8 <= len(token) <= 128):
            return _err("token_required", "브라우저 토큰이 필요해요. 새로고침 후 다시 시도해 주세요.")
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            if b.get("locked"):
                return _err("locked", "지금은 호스트가 작성을 잠가 두었어요.", 403)

            text = _clean_multiline(data.get("text"))
            if len(text) > MAX_TEXT:
                return _err("text_too_long", f"글은 {MAX_TEXT}자까지 쓸 수 있어요.")
            author = _clean_line(data.get("author"))[:MAX_AUTHOR] or "익명"
            if profanity.contains_profanity(text) or profanity.contains_profanity(author):
                return _err("profanity", PROFANITY_MSG)
            color = str(data.get("color") or "yellow")
            if color not in CARD_COLORS:
                return _err("invalid_color", "사용할 수 없는 카드 색이에요.")
            columns = b.get("columns") or []
            section = _clean_line(data.get("section"))[:MAX_COLUMN_NAME]
            if columns:
                if not section:
                    section = columns[0]
                elif section not in columns:
                    return _err("invalid_section", "없는 섹션이에요.")

            image = ""
            image_w = image_h = 0
            raw_image = data.get("image")
            if raw_image:
                ok, res = _decode_image(raw_image)
                if not ok:
                    return _err(res[0], res[1])
                raw_bytes, ext = res
                fname = secrets.token_hex(8) + "." + ext
                try:
                    with open(os.path.join(store.upload_dir, fname), "wb") as f:
                        f.write(raw_bytes)
                except Exception as exc:
                    print(f"[board] 사진 저장 실패: {exc}")
                    return _err("image_save_failed", "사진을 저장하지 못했어요.", 500)
                image = f"/board/media/{fname}"
                image_w = _clamp_int(data.get("imageW"), 0, 4000, 0)
                image_h = _clamp_int(data.get("imageH"), 0, 4000, 0)

            if not text and not image:
                return _err("empty", "글 내용이나 사진을 넣어 주세요.")
            if len(b.get("posts") or []) >= MAX_POSTS:
                return _err("board_full", "글이 너무 많아요. 호스트가 보드를 정리해 주세요.")

            approved = not b.get("approval")
            now = _now_ms()
            post = {
                "id": _new_id("p"),
                "ownerHash": _token_hash(token),
                "text": text,
                "color": color,
                "author": author,
                "section": section,
                "image": image,
                "imageW": image_w,
                "imageH": image_h,
                "createdAt": now,
                "updatedAt": now,
                "pinned": False,
                "approved": approved,
                "reactions": {},
                "comments": [],
            }
            b.setdefault("posts", []).append(post)
            b["updatedAt"] = now
            store.save()
            actor = post["ownerHash"]
            pub_for_owner = _public_post(post, actor, False)
            pub_public = _public_post(post, "", False)
            pub_host = _public_post(post, "", True)

        if approved:
            socketio.emit("board:post", {"boardId": board_id, "post": pub_public, "actorKey": actor}, to=_room(board_id))
        else:
            socketio.emit("board:pending", {"boardId": board_id, "post": pub_host, "actorKey": actor}, to=_host_room(board_id))
        return jsonify({"ok": True, "pending": not approved, "post": pub_for_owner})

    @bp.route("/board/api/boards/<board_id>/posts/<post_id>/edit", methods=["POST"])
    def api_post_edit(board_id, post_id):
        data = request.get_json(silent=True) or {}
        token = str(data.get("token") or "").strip()
        th = _token_hash(token) if token else ""
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            post = _find_post(b, post_id)
            if post is None:
                return _err("not_found", "글을 찾을 수 없어요.", 404)
            is_host = _pin_ok(b, data.get("pin"))
            is_owner = bool(th and post.get("ownerHash") == th)
            if not (is_host or is_owner):
                return _err("forbidden", "내가 쓴 글이거나 호스트만 수정할 수 있어요.", 403)

            changes: dict = {}
            if "text" in data:
                text = _clean_multiline(data.get("text"))
                if len(text) > MAX_TEXT:
                    return _err("text_too_long", f"글은 {MAX_TEXT}자까지 쓸 수 있어요.")
                if profanity.contains_profanity(text):
                    return _err("profanity", PROFANITY_MSG)
                changes["text"] = text
            if "color" in data:
                color = str(data.get("color") or "")
                if color not in CARD_COLORS:
                    return _err("invalid_color", "사용할 수 없는 카드 색이에요.")
                changes["color"] = color
            if "section" in data:
                section = _clean_line(data.get("section"))[:MAX_COLUMN_NAME]
                columns = b.get("columns") or []
                if section and columns and section not in columns:
                    return _err("invalid_section", "없는 섹션이에요.")
                changes["section"] = section
            new_text = changes.get("text", post.get("text", ""))
            if not new_text and not post.get("image"):
                return _err("empty", "글 내용이나 사진을 넣어 주세요.")

            post.update(changes)
            post["updatedAt"] = _now_ms()
            b["updatedAt"] = post["updatedAt"]
            store.save()
            approved = bool(post.get("approved", True))
            pub_public = _public_post(post, "", is_host)
            pub_owner = _public_post(post, th, is_host)
            pub_host = _public_post(post, "", True)

        payload = {
            "boardId": board_id,
            "postId": post_id,
            "text": post.get("text", ""),
            "color": post.get("color", "yellow"),
            "section": post.get("section", ""),
            "updatedAt": post["updatedAt"],
            "post": pub_public,
        }
        if approved:
            socketio.emit("board:post_updated", payload, to=_room(board_id))
        else:
            socketio.emit("board:pending", {"boardId": board_id, "post": pub_host, "actorKey": -1}, to=_host_room(board_id))
        return jsonify({"ok": True, "post": pub_owner})

    @bp.route("/board/api/boards/<board_id>/posts/<post_id>/delete", methods=["POST"])
    def api_post_delete(board_id, post_id):
        data = request.get_json(silent=True) or {}
        token = str(data.get("token") or "").strip()
        th = _token_hash(token) if token else ""
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            post = _find_post(b, post_id)
            if post is None:
                return _err("not_found", "글을 찾을 수 없어요.", 404)
            is_host = _pin_ok(b, data.get("pin"))
            is_owner = bool(th and post.get("ownerHash") == th)
            if not (is_host or is_owner):
                return _err("forbidden", "내가 쓴 글이거나 호스트만 삭제할 수 있어요.", 403)
            image = post.get("image", "")
            b["posts"] = [p for p in b.get("posts") or [] if p["id"] != post_id]
            b["updatedAt"] = _now_ms()
            store.save()
        store.remove_file(image)
        payload = {"boardId": board_id, "postId": post_id}
        socketio.emit("board:post_deleted", payload, to=_room(board_id))
        socketio.emit("board:post_deleted", payload, to=_host_room(board_id))
        return jsonify({"ok": True})

    @bp.route("/board/api/boards/<board_id>/posts/<post_id>/pin", methods=["POST"])
    def api_post_pin(board_id, post_id):
        data = request.get_json(silent=True) or {}
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            if not _pin_ok(b, data.get("pin")):
                return _err("forbidden", "호스트 PIN이 필요해요.", 403)
            post = _find_post(b, post_id)
            if post is None:
                return _err("not_found", "글을 찾을 수 없어요.", 404)
            pinned = (not bool(post.get("pinned"))) if "pinned" not in data else bool(data.get("pinned"))
            post["pinned"] = pinned
            post["updatedAt"] = _now_ms()
            b["updatedAt"] = post["updatedAt"]
            store.save()
            approved = bool(post.get("approved", True))
            pub = _public_post(post, "", True)
        payload = {"boardId": board_id, "postId": post_id, "pinned": pinned, "post": pub}
        if approved:
            socketio.emit("board:post_pinned", payload, to=_room(board_id))
        else:
            socketio.emit("board:pending", {"boardId": board_id, "post": pub, "actorKey": -1}, to=_host_room(board_id))
        return jsonify({"ok": True, "pinned": pinned, "post": pub})

    @bp.route("/board/api/boards/<board_id>/posts/<post_id>/approve", methods=["POST"])
    def api_post_approve(board_id, post_id):
        data = request.get_json(silent=True) or {}
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            if not _pin_ok(b, data.get("pin")):
                return _err("forbidden", "호스트 PIN이 필요해요.", 403)
            post = _find_post(b, post_id)
            if post is None:
                return _err("not_found", "글을 찾을 수 없어요.", 404)
            post["approved"] = True
            post["updatedAt"] = _now_ms()
            b["updatedAt"] = post["updatedAt"]
            store.save()
            pub = _public_post(post, "", False)
        socketio.emit("board:post", {"boardId": board_id, "post": pub, "actorKey": -1}, to=_room(board_id))
        return jsonify({"ok": True, "post": pub})

    @bp.route("/board/api/boards/<board_id>/posts/<post_id>/react", methods=["POST"])
    def api_post_react(board_id, post_id):
        data = request.get_json(silent=True) or {}
        token = str(data.get("token") or "").strip()
        if not (8 <= len(token) <= 128):
            return _err("token_required", "브라우저 토큰이 필요해요. 새로고침 후 다시 시도해 주세요.")
        reaction = str(data.get("reaction") or "")
        if reaction not in REACTIONS:
            return _err("invalid_reaction", "지원하지 않는 반응이에요.")
        reactor = _token_hash(token)
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            post = _find_post(b, post_id)
            if post is None or not post.get("approved", True):
                return _err("not_found", "글을 찾을 수 없어요.", 404)
            reacts = post.setdefault("reactions", {})
            arr = reacts.setdefault(reaction, [])
            if reactor in arr:
                arr.remove(reactor)
                action = "removed"
            else:
                arr.append(reactor)
                action = "added"
            counts = {k: len(reacts.get(k, [])) for k in REACTIONS}
            my = [k for k in REACTIONS if reactor in reacts.get(k, [])]
            b["updatedAt"] = _now_ms()
            store.save()
        payload = {"boardId": board_id, "postId": post_id, "reaction": reaction, "action": action,
                   "reactions": counts, "reactorKey": reactor}
        socketio.emit("board:reaction", payload, to=_room(board_id))
        return jsonify({"ok": True, "reaction": reaction, "action": action, "reactions": counts, "myReactions": my})

    @bp.route("/board/api/boards/<board_id>/posts/<post_id>/comments", methods=["POST"])
    def api_comment_create(board_id, post_id):
        data = request.get_json(silent=True) or {}
        token = str(data.get("token") or "").strip()
        if not (8 <= len(token) <= 128):
            return _err("token_required", "브라우저 토큰이 필요해요. 새로고침 후 다시 시도해 주세요.")
        text = _clean_multiline(data.get("text"))
        if not text:
            return _err("empty", "댓글 내용을 입력해 주세요.")
        if len(text) > MAX_COMMENT:
            return _err("text_too_long", f"댓글은 {MAX_COMMENT}자까지 쓸 수 있어요.")
        author = _clean_line(data.get("author"))[:MAX_AUTHOR] or "익명"
        if profanity.contains_profanity(text) or profanity.contains_profanity(author):
            return _err("profanity", PROFANITY_MSG)
        owner = _token_hash(token)
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            post = _find_post(b, post_id)
            if post is None or not post.get("approved", True):
                return _err("not_found", "글을 찾을 수 없어요.", 404)
            comment = {"id": _new_id("c"), "text": text, "author": author, "createdAt": _now_ms(), "ownerHash": owner}
            post.setdefault("comments", []).append(comment)
            post["updatedAt"] = comment["createdAt"]
            b["updatedAt"] = comment["createdAt"]
            store.save()
            count = len(post["comments"])
            pub_public = {"id": comment["id"], "text": comment["text"], "author": comment["author"],
                          "createdAt": comment["createdAt"], "mine": False, "canDelete": False}
            pub_owner = {"id": comment["id"], "text": comment["text"], "author": comment["author"],
                         "createdAt": comment["createdAt"], "mine": True, "canDelete": True}
        socketio.emit("board:comment", {"boardId": board_id, "postId": post_id, "comment": pub_public,
                                        "actorKey": owner, "commentCount": count}, to=_room(board_id))
        return jsonify({"ok": True, "comment": pub_owner, "commentCount": count})

    @bp.route("/board/api/boards/<board_id>/comments/<comment_id>/delete", methods=["POST"])
    def api_comment_delete(board_id, comment_id):
        data = request.get_json(silent=True) or {}
        token = str(data.get("token") or "").strip()
        th = _token_hash(token) if token else ""
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            post, comment = _find_comment(b, comment_id)
            if post is None or comment is None:
                return _err("not_found", "댓글을 찾을 수 없어요.", 404)
            is_host = _pin_ok(b, data.get("pin"))
            is_owner = bool(th and comment.get("ownerHash") == th)
            if not (is_host or is_owner):
                return _err("forbidden", "내가 쓴 댓글이거나 호스트만 삭제할 수 있어요.", 403)
            post["comments"] = [c for c in post.get("comments") or [] if c["id"] != comment_id]
            post["updatedAt"] = _now_ms()
            b["updatedAt"] = post["updatedAt"]
            store.save()
            count = len(post["comments"])
            post_id = post["id"]
        socketio.emit("board:comment_deleted", {"boardId": board_id, "postId": post_id, "commentId": comment_id,
                                                "commentCount": count}, to=_room(board_id))
        socketio.emit("board:comment_deleted", {"boardId": board_id, "postId": post_id, "commentId": comment_id,
                                                "commentCount": count}, to=_host_room(board_id))
        return jsonify({"ok": True, "commentCount": count})

    @bp.route("/board/api/boards/<board_id>/clear", methods=["POST"])
    def api_board_clear(board_id):
        data = request.get_json(silent=True) or {}
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            if not _pin_ok(b, data.get("pin")):
                return _err("forbidden", "호스트 PIN이 필요해요.", 403)
            files = [p.get("image", "") for p in b.get("posts") or []]
            b["posts"] = []
            b["updatedAt"] = _now_ms()
            store.save()
        for f in files:
            store.remove_file(f)
        socketio.emit("board:cleared", {"boardId": board_id}, to=_room(board_id))
        socketio.emit("board:cleared", {"boardId": board_id}, to=_host_room(board_id))
        return jsonify({"ok": True})

    # ------------------------------------------------------------- 내보내기
    @bp.route("/board/api/boards/<board_id>/export", methods=["GET"])
    def api_board_export(board_id):
        pin = str(request.args.get("pin") or "").strip()
        fmt = str(request.args.get("format") or "json").lower()
        if fmt not in ("json", "csv"):
            return _err("invalid_format", "json 또는 csv 로 내보낼 수 있어요.")
        origin = url_utils.get_public_origin(request)
        with store.lock:
            b = _get_board(board_id)
            if b is None:
                return _err("not_found", "보드를 찾을 수 없어요.", 404)
            if not _pin_ok(b, pin):
                return _err("forbidden", "호스트 PIN이 필요해요.", 403)
            if fmt == "json":
                rows = []
                for p in b.get("posts") or []:
                    reacts = p.get("reactions") or {}
                    rows.append({
                        "id": p["id"],
                        "createdAt": _iso_utc(p["createdAt"]),
                        "updatedAt": _iso_utc(p.get("updatedAt", p["createdAt"])),
                        "author": p.get("author", "익명"),
                        "text": p.get("text", ""),
                        "color": p.get("color", "yellow"),
                        "section": p.get("section", ""),
                        "pinned": bool(p.get("pinned")),
                        "approved": bool(p.get("approved", True)),
                        "reactions": {k: len(reacts.get(k, [])) for k in REACTIONS},
                        "comments": [
                            {"author": c["author"], "text": c["text"], "createdAt": _iso_utc(c["createdAt"])}
                            for c in p.get("comments") or []
                        ],
                        "image": (origin + p["image"]) if p.get("image") else "",
                    })
                doc = {
                    "exportedAt": _iso_utc(_now_ms()),
                    "board": _public_meta(b),
                    "posts": rows,
                }
                body = json.dumps(doc, ensure_ascii=False, indent=2)
                resp = Response(body, mimetype="application/json; charset=utf-8")
                resp.headers["Content-Disposition"] = f'attachment; filename="board-{b["id"]}.json"'
                resp.headers["Cache-Control"] = "no-store"
                return resp

            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["번호", "작성시간(KST)", "작성자", "섹션", "내용", "색상", "고정", "승인", "반응(합)", "댓글수", "댓글", "사진"])
            for i, p in enumerate(b.get("posts") or [], 1):
                reacts = p.get("reactions") or {}
                total_react = sum(len(reacts.get(k, [])) for k in REACTIONS)
                comments = " | ".join(f'{c["author"]}: {c["text"]}' for c in p.get("comments") or [])
                w.writerow([
                    i, _kst(p["createdAt"]), p.get("author", "익명"), p.get("section", ""), p.get("text", ""),
                    p.get("color", "yellow"), "Y" if p.get("pinned") else "", "Y" if p.get("approved", True) else "N",
                    total_react, len(p.get("comments") or []), comments,
                    (origin + p["image"]) if p.get("image") else "",
                ])
            body = "\ufeff" + buf.getvalue()  # 엑셀 한글 깨짐 방지 BOM
            resp = Response(body, mimetype="text/csv; charset=utf-8")
            resp.headers["Content-Disposition"] = f'attachment; filename="board-{b["id"]}.csv"'
            resp.headers["Cache-Control"] = "no-store"
            return resp

    @bp.route("/board/media/<path:filename>")
    def board_media(filename):
        if not _MEDIA_NAME_RE.match(filename or ""):
            abort(404)
        return send_from_directory(store.upload_dir, filename, max_age=3600)

    app.register_blueprint(bp)

    # ------------------------------------------------------------- Socket.IO
    def _presence_count(bid: str) -> int:
        return len(store.presence.get(bid, ()))

    def _leave_sid(sid: str):
        """store.lock 안에서 호출. 접속자 집합에서 빼고 인원을 알린다."""
        bid = store.sids.pop(sid, None)
        if not bid:
            return
        s = store.presence.get(bid)
        if s is not None:
            s.discard(sid)
            if not s:
                store.presence.pop(bid, None)
        try:
            socketio.emit("board:presence", {"boardId": bid, "count": _presence_count(bid)}, to=_room(bid))
        except Exception:
            pass

    def cleanup_sid(sid: str):
        with store.lock:
            _leave_sid(sid)

    store.cleanup_sid = cleanup_sid  # app.py disconnect 핸들러에서 호출

    @socketio.on("board:join")
    def on_board_join(data):
        data = data or {}
        bid = str(data.get("boardId") or "")
        token = str(data.get("token") or "").strip()
        pin = str(data.get("pin") or "").strip()
        sid = request.sid
        with store.lock:
            b = _get_board(bid)
            if b is None:
                return {"ok": False, "error": "not_found", "message": "보드를 찾을 수 없어요."}
            is_host = _pin_ok(b, pin)
            snapshot = _public_board(b, host=is_host, token=token)
            old = store.sids.get(sid)
            if old and old != bid:
                _leave_sid(sid)
                try:
                    leave_room(_room(old))
                    leave_room(_host_room(old))
                except Exception:
                    pass
            join_room(_room(bid))
            if is_host:
                join_room(_host_room(bid))
            else:
                try:
                    leave_room(_host_room(bid))  # 호스트 모드 종료 시 승인 대기방에서도 나간다
                except Exception:
                    pass
            store.sids[sid] = bid
            store.presence.setdefault(bid, set()).add(sid)
            count = len(store.presence[bid])
        snapshot.update({
            "host": is_host,
            "readerKey": _token_hash(token) if token else "",
            "online": count,
            "serverNow": _now_ms(),
        })
        socketio.emit("board:presence", {"boardId": bid, "count": count}, to=_room(bid))
        return {"ok": True, "board": snapshot, "host": is_host}

    return store
